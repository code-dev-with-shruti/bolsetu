"""The conversation: understand, check, ask or read back, and save only after a yes."""
import logging
import unicodedata
import uuid
from datetime import timedelta

from pydantic import ValidationError
from sqlalchemy import select, update

from . import ai, ledger
from .db import session
from .ledger import UNIT_HI, RecordError, inr, num
from .models import ConversationSession, PendingAction, now

log = logging.getLogger("uvicorn.error")

# An old question or an entry nobody answered must not be picked up by a later "yes".
EXPIRES = timedelta(minutes=5)

# A plain yes or no is matched here, so it costs no credits and the model cannot misread it.
YES = set("हाँ हां हा जी ओके ठीक सही बिल्कुल लिखो लिख haan han haa ha ji yes yeah ok okay theek "
          "thik sahi bilkul likho likh confirm".split())
NO = set("नहीं नही ना मत रद्द कैंसिल गलत ग़लत nahi nahin nai na no mat cancel galat".split())
FILLER = set("है दो कर करो दीजिए अरे hai do kar karo dijiye are please".split())
NEW = set("नया नई naya nayi new".split())

UNIT_WORDS = {
    "kg": {"kg", "kgs", "kilo", "kilos", "kilogram", "kilograms"},
    "litre": {"l", "litre", "litres", "liter", "liters"},
    "packet": {"packet", "packets", "pkt", "pack", "packs"},
    "piece": {"piece", "pieces", "pc", "pcs"},
}


def words(text):
    return [w for w in (part.strip("।,.!?-'\"") for part in
                        unicodedata.normalize("NFC", text).casefold().split()) if w]


def yes_or_no(text):
    """True, False, or None when the words say more than a plain yes or no."""
    said = set(words(text))
    if not said or said - YES - NO - FILLER:
        return None
    if said & NO:
        return False
    return True if said & YES else None


def reply(status, hi, en, **extra):
    return {"status": status, "say": hi, "say_en": en, **extra}


def refused(exc):
    return reply("refused", exc.hi, exc.en)


NOTHING_SAVED = ("ठीक है, कुछ नहीं लिखा।", "Okay, nothing was saved.")


class Turn:
    """One request from one shopkeeper."""

    def __init__(self, db, shop, text):
        self.db, self.shop, self.text = db, shop, text

    def ask(self, hi, en):
        """Ask a question and remember what it was about. Nothing is saved."""
        row = self.db.get(ConversationSession, self.shop.id)
        row.open_question = {"text": self.text, "asked": en}
        row.updated_at = now()
        return reply("question", hi, en)

    def propose(self, action, hi, en):
        """Read an entry back. It is saved only if this id is confirmed."""
        ledger.check(self.db, self.shop.business_id, action)
        _drop_pending(self.db, self.shop.id, "replaced")
        id_ = uuid.uuid4().hex
        self.db.add(PendingAction(id=id_, session_id=self.shop.id, action=action, heard=self.text))
        return reply("confirm", hi, en, id=id_, action=action)


def _drop_pending(db, session_id, status):
    db.execute(update(PendingAction).where(PendingAction.session_id == session_id,
                                           PendingAction.status == "pending").values(status=status))


def handle(shop, text):
    """Answer one spoken or typed request. `shop` is the caller's ConversationSession."""
    answer = yes_or_no(text)
    with session() as db:
        pending = db.scalar(select(PendingAction).where(
            PendingAction.session_id == shop.id, PendingAction.status == "pending",
            PendingAction.created_at > now() - EXPIRES))
        row = db.get(ConversationSession, shop.id)
        question = row.open_question if row.updated_at > now() - EXPIRES else None
        customers = ledger.customers(db, shop.business_id)
        products = ledger.products(db, shop.business_id)

    if pending:
        if answer is True:
            return confirm(shop, pending.id)
        if answer is False:
            return cancel(shop, pending.id)
        if set(words(text)) & NO:  # "Nahi, 300 likho" corrects what was read back.
            question = {"text": pending.heard, "asked": "Should I save this?"}
    elif answer is not None and not question:
        return reply("answer", "अभी कोई एंट्री बाकी नहीं है। बोलिए, क्या लिखना है?",
                     "Nothing is waiting for a yes. What should I write down?")

    full = f"{question['text']} / {text}" if question else text
    try:
        req = ai.understand(text, question, customers, products)
    except ValidationError as exc:
        log.warning("Model reply rejected: %s", exc)
        req = None

    try:
        with session() as db:
            # Anything other than a yes means the last read-back no longer stands.
            _drop_pending(db, shop.id, "replaced")
            db.get(ConversationSession, shop.id).open_question = None
            turn = Turn(db, shop, full)
            if req is None:
                return turn.ask("समझ नहीं आया, फिर से बोलिए।", "I did not get that. Please say it again.")
            try:
                return respond(turn, req)
            except RecordError as exc:
                return refused(exc)
    finally:
        log.info("Request handled: %s", req.intent if req else "not understood")


def respond(turn, req):
    db, shop_id = turn.db, turn.shop.business_id
    customers, products = ledger.customers(db, shop_id), ledger.products(db, shop_id)
    c = next((x for x in customers if x["id"] == req.customer_id), None)
    p = next((x for x in products if x["id"] == req.product_id), None)

    if req.intent == "unsupported":
        return reply("answer", "मैं स्टॉक, बिक्री और उधार का हिसाब रख सकती हूँ।",
                     "I can keep track of stock, sales and credit.")
    if req.intent == "daily_summary":
        t = ledger.daily_report(db, shop_id)
        return reply("answer",
                     f"आज की नकद बिक्री {inr(t['cash_sales'])}, उधार बिक्री {inr(t['credit_sales'])}, "
                     f"और उधार वसूली {inr(t['repayments'])} है।",
                     f"Today: {inr(t['cash_sales'])} in cash sales, {inr(t['credit_sales'])} on credit "
                     f"and {inr(t['repayments'])} repaid.")
    if req.intent == "low_stock":
        return low_stock_reply([x for x in products if x["low"]])
    if req.intent == "undo_last":
        last = ledger.transactions(db, shop_id, limit=1, posted_only=True)
        if not last:
            return reply("answer", "हटाने के लिए कोई एंट्री नहीं है।", "There is no entry to undo.")
        return propose_undo(turn, last[0])
    if req.intent == "check_balance":
        if c:
            return reply("answer", f"{c['name_hi']} का कुल उधार {inr(c['balance'])} है।",
                         f"{c['name']} owes {inr(c['balance'])}.")
        if req.new_customer or req.new_customer_hi:
            return turn.ask("यह नाम खाते में नहीं मिला। किस ग्राहक का नाम है?",
                            "I could not find that name in the khata. Which customer?")
        total = sum(x["balance"] for x in customers)
        return reply("answer", f"सब ग्राहकों का कुल उधार {inr(total)} है।",
                     f"All customers together owe {inr(total)}.")
    if req.intent in ("credit_sale", "repayment", "unclear_payment"):
        return about_customer(turn, req, customers, c, p)
    return about_product(turn, req, products, p)


def low_stock_reply(low):
    if not low:
        return reply("answer", "सब सामान काफ़ी है।", "Nothing is running low.")
    hi = ", ".join(f"{p['name_hi']} {num(p['stock'])} {p['unit_hi']}" for p in low[:5])
    en = ", ".join(f"{p['name']} {num(p['stock'])} {p['unit']}" for p in low[:5])
    return reply("answer", f"यह सामान कम है: {hi}।", f"Running low: {en}.")


def about_customer(turn, req, customers, c, p):
    new = None
    if not c and req.intent == "credit_sale" and (req.new_customer or req.new_customer_hi):
        c = ledger.find(customers, req.new_customer, req.new_customer_hi)
        if not c:
            new = names(req.new_customer, req.new_customer_hi)
            similar = ledger.find_similar(customers, *new.values())
            if similar and not set(words(turn.text)) & NEW:
                return turn.ask(
                    f"क्या यह {similar['name_hi']} है, या {new['name_hi']} नया ग्राहक है?",
                    f"Is this {similar['name']}, or is {new['name']} a new customer?")
            c = new
    if not c:
        return turn.ask("किस ग्राहक का नाम है? यह नाम खाते में नहीं मिला।",
                        "Which customer? I could not find that name in the khata.")

    goods = p if req.intent == "credit_sale" and p and req.quantity else None
    if goods and not same_unit(req.unit, goods):
        return ask_quantity(turn, goods)
    amount = req.amount
    if not amount and goods and goods["price"]:
        amount = round(req.quantity * goods["price"])
    if not amount:
        return turn.ask("कितने रुपये?", "How many rupees?")
    if req.intent == "unclear_payment":
        return turn.ask(f"{c['name_hi']} ने {inr(amount)} उधार चुकाया, या यह नई बिक्री है?",
                        f"Did {c['name']} repay {inr(amount)}, or is this a new sale?")

    action = {"type": req.intent, "customer_id": c.get("id"), "amount": amount}
    if req.intent == "repayment":
        return turn.propose(action, f"{c['name_hi']} ने {inr(amount)} चुकाए, जमा कर दूँ?",
                            f"Record {inr(amount)} repaid by {c['name']}?")
    hi, en = f"{inr(amount)} का उधार", f"{inr(amount)} credit"
    if goods:
        action.update(product_id=goods["id"], quantity=req.quantity)
        hi = f"{num(req.quantity)} {goods['unit_hi']} {goods['name_hi']}, {hi}"
        en = f"{num(req.quantity)} {goods['unit']} of {goods['name']}, {en}"
    hi, en = f"{c['name_hi']} के खाते में {hi} लिख दूँ?", f"Add {en} to {c['name']}'s khata?"
    if new:
        action["new_customer"] = new
        hi, en = f"{c['name_hi']} नया ग्राहक है। {hi}", f"{c['name']} is a new customer. {en}"
    return turn.propose(action, hi, en)


def about_product(turn, req, products, p):
    new = None
    if not p and req.intent == "add_stock" and (req.new_item or req.new_item_hi):
        p = ledger.find(products, req.new_item, req.new_item_hi)
        if not p:
            new = names(req.new_item, req.new_item_hi)
            spoken = (req.unit or "").strip().lower()
            unit = next((u for u, w in UNIT_WORDS.items() if spoken in w | {UNIT_HI[u]}), None)
            if not unit:
                return turn.ask(f"{new['name_hi']} कितना है? किलो, लीटर, पैकेट या पीस में बताइए।",
                                f"How much {new['name']}? Say it in kg, litres, packets or pieces.")
            new["unit"] = unit
            p = {**new, "unit_hi": UNIT_HI[unit]}
    if not p:
        return turn.ask("कौन सा सामान? यह स्टॉक में नहीं मिला।",
                        "Which product? I could not find it in stock.")
    if req.intent == "check_stock":
        return reply("answer", f"{num(p['stock'])} {p['unit_hi']} {p['name_hi']} बचा है।",
                     f"{num(p['stock'])} {p['unit']} of {p['name']} left.")
    if not req.quantity or not same_unit(req.unit, p):
        return ask_quantity(turn, p)

    qty_hi = f"{num(req.quantity)} {p['unit_hi']} {p['name_hi']}"
    qty_en = f"{num(req.quantity)} {p['unit']} of {p['name']}"
    action = {"type": req.intent, "product_id": p.get("id"), "quantity": req.quantity}
    if req.intent == "add_stock":
        hi, en = f"स्टॉक में {qty_hi} जोड़ दूँ?", f"Add {qty_en} to stock?"
        if new:
            action["new_product"] = new
            hi, en = f"{p['name_hi']} नया सामान है। {hi}", f"{p['name']} is a new item. {en}"
        return turn.propose(action, hi, en)
    amount = req.amount or (round(req.quantity * p["price"]) if p["price"] else None)
    if not amount:
        return turn.ask(f"{qty_hi} कितने रुपये में बेचा?", f"How much did {qty_en} sell for?")
    action["amount"] = amount
    return turn.propose(action, f"{qty_hi} की बिक्री, {inr(amount)}, लिख दूँ?",
                        f"Record a sale of {qty_en} for {inr(amount)}?")


def ask_quantity(turn, p):
    return turn.ask(f"कितने {p['unit_hi']} {p['name_hi']}?", f"How many {p['unit']} of {p['name']}?")


def same_unit(spoken, p):
    return not spoken or spoken.strip().lower() in UNIT_WORDS[p["unit"]] | {p["unit_hi"]}


def names(name, name_hi):
    name = (name or name_hi).strip()
    return {"name": name[:1].upper() + name[1:], "name_hi": (name_hi or name).strip()}


def propose_undo(turn, t):
    what = {"credit_sale": ("उधार", "credit"), "repayment": ("वसूली", "repayment"),
            "sale": ("बिक्री", "sale"), "add_stock": ("स्टॉक", "stock")}[t["type"]]
    who = t["customer"] or t["product"]
    size = inr(t["amount"]) if t["amount"] else f"{num(t['quantity'])} {t['unit']}"
    size_hi = inr(t["amount"]) if t["amount"] else f"{num(t['quantity'])} {UNIT_HI[t['unit']]}"
    who_hi = ledger.find(ledger.customers(turn.db, turn.shop.business_id)
                         + ledger.products(turn.db, turn.shop.business_id), who)["name_hi"]
    return turn.propose({"type": "undo", "transaction_id": t["id"]},
                        f"एंट्री {t['number']}, {who_hi}, {what[0]} {size_hi}, हटा दूँ?",
                        f"Undo entry {t['number']}: {who}, {what[1]} {size}?")


def undo(shop, transaction_id):
    """Undo picked from the list on screen. It is read back like any other change."""
    with session() as db:
        found = ledger.transactions(db, shop.business_id, transaction_id=transaction_id,
                                    posted_only=True)
        if not found:
            return reply("refused", "यह एंट्री नहीं मिली या पहले ही हट चुकी है।",
                         "That entry was not found, or it is already undone.")
        db.get(ConversationSession, shop.id).open_question = None
        try:
            return propose_undo(Turn(db, shop, f"Undo entry {found[0]['number']}"), found[0])
        except RecordError as exc:
            return refused(exc)


def confirm(shop, id_):
    """Save a confirmed entry once. Confirming it again returns the same receipt."""
    try:
        with session() as db:
            ledger.lock(db, shop.business_id)
            pending = db.scalar(select(PendingAction).where(
                PendingAction.id == id_, PendingAction.session_id == shop.id))
            if pending and pending.status == "confirmed":
                return pending.result
            if (not pending or pending.status != "pending"
                    or pending.created_at <= now() - EXPIRES):
                raise RecordError("यह एंट्री अब बाकी नहीं है, फिर से बोलिए।",
                                  "This entry is no longer waiting. Please say it again.")
            t = ledger.post(db, shop.business_id, shop.user_id, pending.action, pending.heard)
            pending.status = "confirmed"
            pending.result = receipt(db, shop.business_id, t, pending.action)
            return pending.result
    except RecordError as exc:
        return refused(exc)


def receipt(db, shop_id, t, action):
    """What to say after saving, using the balance and stock now in the database."""
    line = ledger.transactions(db, shop_id, transaction_id=t.id)[0]
    hi, en = ("हटा दिया।", "Undone.") if action["type"] == "undo" else ("लिख दिया।", "Saved.")
    if t.customer_id:
        c = ledger.customer(db, shop_id, t.customer_id)
        hi += f" {c['name_hi']} का कुल उधार अब {inr(c['balance'])} है।"
        en += f" {c['name']} now owes {inr(c['balance'])}."
    else:
        p = ledger.find(ledger.products(db, shop_id), line["product"])
        hi += f" अब {num(p['stock'])} {p['unit_hi']} {p['name_hi']} स्टॉक में है।"
        en += f" {num(p['stock'])} {p['unit']} of {p['name']} now in stock."
    return reply("saved", hi, en, transaction=line)


def cancel(shop, id_):
    with session() as db:
        db.execute(update(PendingAction).where(
            PendingAction.id == id_, PendingAction.session_id == shop.id,
            PendingAction.status == "pending").values(status="cancelled"))
    return reply("answer", *NOTHING_SAVED)
