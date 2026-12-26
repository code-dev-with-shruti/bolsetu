"""BolSetu: speak a shop entry, hear it back, confirm, saved."""
import logging
import os
from pathlib import Path

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, File, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field, ValidationError
from sarvamai.core.api_error import ApiError

import sarvam
import store
from store import RecordError, inr, num

HERE = Path(__file__).parent
load_dotenv(HERE / ".env")
log = logging.getLogger("uvicorn.error")
app = FastAPI(title="BolSetu")
store.init()

# One shopkeeper, one conversation: the request a question was asked about.
conversation = {"earlier": None}


class Text(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class ActionId(BaseModel):
    id: str


@app.exception_handler(ApiError)
def sarvam_error(_, exc):
    log.error("Sarvam API error %s: %s", exc.status_code, exc.body)
    hint = {403: "Check SARVAM_API_KEY in .env.", 402: "The Sarvam account is out of credits.",
            429: "Too many requests. Wait a moment and try again."}.get(exc.status_code, "")
    detail = exc.body.get("error", exc.body) if isinstance(exc.body, dict) else exc.body
    message = detail.get("message", detail) if isinstance(detail, dict) else detail
    return JSONResponse({"detail": f"Sarvam API {exc.status_code}: {message} {hint}".strip()}, 502)


def reply(status, hi, en, **extra):
    return {"status": status, "say": hi, "say_en": en, **extra}


def ask(text, hi, en):
    """Ask a question and remember what it was about. Nothing is saved."""
    conversation["earlier"] = text
    return reply("question", hi, en)


def handle(text):
    earlier = conversation["earlier"]
    conversation["earlier"] = None
    full = f"{earlier} / {text}" if earlier else text
    with store.connect() as db:
        customers, products = store.customers(db), store.products(db)
    try:
        req = sarvam.understand(text, earlier, customers, products)
    except ValidationError as exc:
        log.warning("Model reply rejected: %s", exc)
        return ask(full, "समझ नहीं आया, फिर से बोलिए।", "I did not get that. Please say it again.")

    with store.connect() as db:
        try:
            return respond(db, req, full)
        except RecordError as exc:
            return reply("refused", exc.hi, exc.en)


def respond(db, req, text):
    c = store.customer(db, req.customer_id) if req.customer_id else None
    p = store.product(db, req.product_id) if req.product_id else None

    if req.intent == "unsupported":
        return reply("answer", "मैं स्टॉक, बिक्री और उधार का हिसाब रख सकती हूँ।",
                     "I can keep track of stock, sales and credit.")

    if req.intent == "daily_summary":
        t = store.today(db)
        return reply("answer",
                     f"आज की नकद बिक्री {inr(t['cash_sales'])} और उधार बिक्री {inr(t['credit_sales'])} है।",
                     f"Today: {inr(t['cash_sales'])} in cash sales and {inr(t['credit_sales'])} on credit.")

    if req.intent == "check_balance":
        if c:
            return reply("answer", f"{c['name_hi']} का कुल उधार {inr(c['balance'])} है।",
                         f"{c['name']} owes {inr(c['balance'])}.")
        total = sum(x["balance"] for x in store.customers(db))
        return reply("answer", f"सब ग्राहकों का कुल उधार {inr(total)} है।",
                     f"All customers together owe {inr(total)}.")

    if req.intent in ("credit_sale", "repayment", "unclear_payment"):
        if not c:
            return ask(text, "किस ग्राहक का नाम है? यह नाम खाते में नहीं मिला।",
                       "Which customer? I could not find that name in the khata.")
        if not req.amount:
            return ask(text, "कितने रुपये?", "How many rupees?")
        if req.intent == "unclear_payment":
            return ask(text, f"{c['name_hi']} ने {inr(req.amount)} उधार चुकाया, या यह नई बिक्री है?",
                       f"Did {c['name']} repay {inr(req.amount)}, or is this a new sale?")
        action = dict(type=req.intent, customer_id=c["id"], product_id=None, quantity=None,
                      amount=req.amount)
        if req.intent == "credit_sale":
            hi = f"{c['name_hi']} के खाते में {inr(req.amount)} का उधार लिख दूँ?"
            en = f"Add {inr(req.amount)} credit to {c['name']}'s khata?"
        else:
            hi = f"{c['name_hi']} ने {inr(req.amount)} चुकाए, जमा कर दूँ?"
            en = f"Record {inr(req.amount)} repaid by {c['name']}?"
        return reply("confirm", hi, en, id=store.propose(db, action), action=action)

    # What is left is about a product.
    is_new = False
    if not p and req.intent == "add_stock" and (req.new_item or req.new_item_hi):
        p = store.find_product(db, req.new_item, req.new_item_hi)
        if not p:
            is_new, p = True, new_product(req)
            if not p["unit"]:
                return ask(text, f"{p['name_hi']} कितना है? किलो, लीटर, पैकेट या पीस में बताइए।",
                           f"How much {p['name']}? Say it in kg, litres, packets or pieces.")
    if not p:
        return ask(text, "कौन सा सामान? यह स्टॉक में नहीं मिला।",
                   "Which product? I could not find it in stock.")
    if req.intent == "check_stock":
        return reply("answer", f"{num(p['stock'])} {p['unit_hi']} {p['name_hi']} बचा है।",
                     f"{num(p['stock'])} {p['unit']} of {p['name']} left.")
    if not req.quantity or (req.unit and req.unit.lower() not in units(p)):
        return ask(text, f"कितने {p['unit_hi']} {p['name_hi']}?", f"How many {p['unit']} of {p['name']}?")

    qty_hi = f"{num(req.quantity)} {p['unit_hi']} {p['name_hi']}"
    qty_en = f"{num(req.quantity)} {p['unit']} of {p['name']}"
    action = dict(type=req.intent, customer_id=None, product_id=p.get("id"), quantity=req.quantity,
                  amount=None)
    if req.intent == "add_stock":
        hi, en = f"स्टॉक में {qty_hi} जोड़ दूँ?", f"Add {qty_en} to stock?"
        if is_new:
            action["new_product"] = p
            hi, en = f"{p['name_hi']} नया सामान है। {hi}", f"{p['name']} is a new item. {en}"
    else:
        if not req.amount and p["price"] is None:
            return ask(text, f"{qty_hi} कितने रुपये में बेचा?", f"How much did {qty_en} sell for?")
        action["amount"] = req.amount or round(req.quantity * p["price"])
        hi = f"{qty_hi} की बिक्री, {inr(action['amount'])}, लिख दूँ?"
        en = f"Record a sale of {qty_en} for {inr(action['amount'])}?"
    return reply("confirm", hi, en, id=store.propose(db, action), action=action)


UNITS = {
    "kg": ("किलो", {"kg", "kgs", "kilo", "kilos", "kilogram", "kilograms"}),
    "litre": ("लीटर", {"l", "litre", "litres", "liter", "liters"}),
    "packet": ("पैकेट", {"packet", "packets", "pkt", "pack", "packs"}),
    "piece": ("पीस", {"piece", "pieces", "pc", "pcs"}),
}


def units(p):
    return UNITS[p["unit"]][1] | {p["unit_hi"]}


def new_product(req):
    """An item the shop has not stocked before. unit is None if it was not said."""
    spoken = (req.unit or "").strip().lower()
    unit = next((u for u, (hi, words) in UNITS.items() if spoken in words | {hi}), None)
    name = (req.new_item or req.new_item_hi).strip()
    return {"name": name[:1].upper() + name[1:], "name_hi": (req.new_item_hi or name).strip(),
            "unit": unit, "unit_hi": UNITS[unit][0] if unit else None}


@app.post("/api/voice")
def voice(audio: UploadFile = File()):
    data = audio.file.read()
    with store.connect() as db:
        names = [x["name_hi"] for x in store.customers(db) + store.products(db)][:50]
    text = sarvam.transcribe(data, audio.filename, audio.content_type, names)
    if not text:
        return reply("answer", "आवाज़ नहीं आई, फिर से बोलिए।", "I could not hear you. Please try again.",
                     heard="")
    return {**handle(text), "heard": text}


@app.post("/api/message")
def message(body: Text):
    return {**handle(body.text), "heard": body.text}


@app.post("/api/confirm")
def confirm(body: ActionId):
    try:
        with store.connect() as db:
            action, number = store.commit(db, body.id)
            if action["customer_id"]:
                c = store.customer(db, action["customer_id"])
                hi = f"लिख दिया। {c['name_hi']} का कुल उधार अब {inr(c['balance'])} है।"
                en = f"Saved. {c['name']} now owes {inr(c['balance'])}."
            else:
                p = store.product(db, action["product_id"])
                hi = f"लिख दिया। अब {num(p['stock'])} {p['unit_hi']} {p['name_hi']} स्टॉक में है।"
                en = f"Saved. {num(p['stock'])} {p['unit']} of {p['name']} now in stock."
    except RecordError as exc:
        return reply("refused", exc.hi, exc.en)
    return reply("saved", hi, en, number=number)


@app.post("/api/cancel")
def cancel(body: ActionId):
    with store.connect() as db:
        store.cancel(db, body.id)
    return reply("answer", "ठीक है, कुछ नहीं लिखा।", "Okay, nothing was saved.")


@app.post("/api/speak")
def speak(body: Text):
    return Response(sarvam.speak(body.text), media_type="audio/wav")


@app.get("/api/state")
def state():
    with store.connect() as db:
        return {"customers": store.customers(db), "products": store.products(db),
                "recent": store.recent(db), "today": store.today(db)}


@app.post("/api/reset")
def reset():
    conversation["earlier"] = None
    store.reset()
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(HERE / "static" / "index.html")


if __name__ == "__main__":
    if not os.environ.get("SARVAM_API_KEY"):
        raise SystemExit("Add your Sarvam key first: copy .env.example to .env and fill in SARVAM_API_KEY.")
    print("BolSetu is running. Open http://localhost:8000 in Chrome.")
    uvicorn.run(app, host="127.0.0.1", port=8000)
