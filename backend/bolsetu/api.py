"""The web API: every address the page calls. It also serves the page itself."""
import hashlib
import logging
import mimetypes
import secrets
from datetime import date, datetime, timedelta
from typing import Annotated, Literal, Optional

import httpx
from fastapi import Cookie, Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sarvamai.core.api_error import ApiError
from sqlalchemy import select

from . import agreement, ai, assistant, config, db, graph, ledger, reports
from .db import session
from .languages import LANGUAGES
from .models import IST, Business, ConversationSession, Message, PendingAction, User, now

log = logging.getLogger("uvicorn.error")
COOKIE = "bolsetu_session"
MAX_AUDIO_BYTES = 2_000_000
MAX_SECONDS = 30  # The longest recording Sarvam's direct speech API takes.

db.init()
app = FastAPI(title="BolSetu", description="Voice-first khata for small shops.")


class Text(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class Speech(Text):
    language: Literal[*LANGUAGES] = "hi-IN"


class Language(BaseModel):
    language: Literal[*LANGUAGES]


class Cost(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    category: Literal[*ledger.COSTS]
    name: Optional[str] = Field(default=None, max_length=40)
    amount: int = Field(gt=0, le=ledger.MAX_AMOUNT)
    day: Optional[date] = None


class Noted(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    note: Optional[str] = Field(default=None, max_length=200)


class Paid(Noted):
    amount: int = Field(gt=0, le=ledger.MAX_AMOUNT)


class Change(Noted):
    amount: Optional[int] = Field(default=None, gt=0, le=ledger.MAX_AMOUNT)
    quantity: Optional[float] = Field(default=None, ge=0.001, le=ledger.MAX_QUANTITY, allow_inf_nan=False)


class StockIn(Noted):
    """More of an item in the list, or a new item with its name and unit."""
    product_id: Optional[int] = None
    name: Optional[str] = Field(default=None, min_length=1, max_length=40)
    unit: Optional[Literal["kg", "litre", "packet", "piece"]] = None
    quantity: float = Field(ge=0.001, le=ledger.MAX_QUANTITY, allow_inf_nan=False)
    amount: Optional[int] = Field(default=None, gt=0, le=ledger.MAX_AMOUNT)

    @model_validator(mode="after")
    def one_item(self):
        if not self.product_id and not (self.name and self.unit):
            raise ValueError("Choose an item, or give the new item's name and unit.")
        return self


class Agreed(BaseModel):
    agreed: bool


class ShopSettings(BaseModel):
    makes_goods: bool


class ActionId(BaseModel):
    id: str = Field(max_length=32)


# Errors

def sarvam_message(exc):
    """What went wrong, in words the shopkeeper can act on. None if it is not a Sarvam failure."""
    if isinstance(exc, ai.Unavailable):
        return 503, str(exc)
    if isinstance(exc, httpx.HTTPError):
        return 502, "Could not reach Sarvam. Check the internet connection and try again."
    hint = {403: "Check SARVAM_API_KEY in .env.", 402: "The Sarvam account is out of credits.",
            429: "Too many requests. Wait a moment and try again."}.get(exc.status_code, "")
    detail = exc.body.get("error", exc.body) if isinstance(exc.body, dict) else exc.body
    message = detail.get("message", detail) if isinstance(detail, dict) else detail
    return 502, f"Sarvam API {exc.status_code}: {message} {hint}".strip()


@app.exception_handler(ai.Unavailable)
@app.exception_handler(httpx.HTTPError)
@app.exception_handler(ApiError)
def sarvam_failed(_: Request, exc):
    status, detail = sarvam_message(exc)
    log.error("Sarvam call failed: %s", detail)
    return JSONResponse({"detail": detail}, status)


# Sessions

@app.middleware("http")
async def know_the_visitor(request: Request, call_next):
    """Lets ai.py count what each browser uses, for VISITOR_CREDIT_LIMIT."""
    token = request.cookies.get(COOKIE)
    ai.visitor.set(hashlib.sha256(token.encode()).hexdigest() if token else None)
    return await call_next(request)


def find_session(token):
    if not token:
        return None
    with session() as s:
        return s.scalar(select(ConversationSession).where(
            ConversationSession.token_hash == hashlib.sha256(token.encode()).hexdigest()))


def current_shop(bolsetu_session: Annotated[Optional[str], Cookie()] = None):
    shop = find_session(bolsetu_session)
    if not shop:
        raise HTTPException(401, "Open the BolSetu page first.")
    return shop


Shop = Annotated[ConversationSession, Depends(current_shop)]


@app.post("/api/session")
def start_session(response: Response, bolsetu_session: Annotated[Optional[str], Cookie()] = None):
    """Give a new browser its own demo shop, so visitors never see each other's records."""
    token = bolsetu_session
    if not find_session(token):
        token = secrets.token_urlsafe(32)
        with session() as s:
            shop, user = ledger.create_demo_shop(s)
            s.add(ConversationSession(token_hash=hashlib.sha256(token.encode()).hexdigest(),
                                      user_id=user.id, business_id=shop.id))
    # Renewed on every visit, so a shop in regular use never loses its records.
    response.set_cookie(COOKIE, token, max_age=365 * 24 * 3600, httponly=True, samesite="lax",
                        secure=config.SECURE_COOKIE)
    return {"ok": True, "mode": config.MODE}


# Talking

def language_of(shop):
    with session() as s:
        return s.get(User, shop.user_id).preferred_language


def localised(shop, reply):
    return ai.in_language(reply, language_of(shop))


def remember(shop, said, reply=None, speaker="shopkeeper"):
    """Save one exchange, so the conversation is still there after a restart."""
    with session() as s:
        if said:
            s.add(Message(session_id=shop.id, speaker=speaker, text=said))
            s.flush()
        if reply:
            s.add(Message(session_id=shop.id, speaker="bolsetu", text=reply["say"],
                          text_en=reply["say_en"], status=reply["status"]))
    return reply


def converse(shop, text):
    try:
        reply = graph.handle(shop, text, language_of(shop))
    except (ApiError, httpx.HTTPError, ai.Unavailable):
        remember(shop, text)
        raise
    return {**remember(shop, text, reply), "heard": text}


@app.get("/api/conversation")
def conversation(shop: Shop, limit: int = Query(default=50, ge=1, le=200)):
    """What was said, oldest first, and the entry still waiting for a yes, if any."""
    with session() as s:
        rows = s.scalars(select(Message).where(Message.session_id == shop.id)
                         .order_by(Message.id.desc()).limit(limit)).all()
        pending = s.scalar(select(PendingAction.id).where(
            PendingAction.session_id == shop.id, PendingAction.status == "pending",
            PendingAction.created_at > now() - assistant.EXPIRES))
    return {"pending_id": pending, "messages": [
        {"speaker": m.speaker, "text": m.text, "text_en": m.text_en, "status": m.status,
         "at": ledger.local(m.created_at)} for m in reversed(rows)]}


@app.post("/api/language")
def set_language(shop: Shop, body: Language):
    """The language BolSetu answers in. It understands all of them at any time."""
    with session() as s:
        s.get(User, shop.user_id).preferred_language = body.language
    return {"ok": True}


@app.post("/api/voice/transcribe")
def transcribe(shop: Shop, audio: UploadFile = File(),
               seconds: float = Form(default=MAX_SECONDS, gt=0, le=MAX_SECONDS)):
    return {"text": hear(shop, audio, seconds)}


def hear(shop, audio, seconds, language="unknown"):
    data = audio.file.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "That recording is too long. Keep it under 30 seconds.")
    with session() as s:
        rows = ledger.customers(s, shop.business_id) + ledger.products(s, shop.business_id)
    return ai.transcribe(data, audio.filename, audio.content_type, seconds,
                         [r["name_hi"] for r in rows][:50], language)


@app.post("/api/assistant/voice")
def voice(shop: Shop, audio: UploadFile = File(),
          seconds: float = Form(default=MAX_SECONDS, gt=0, le=MAX_SECONDS)):
    text = hear(shop, audio, seconds)
    if not text:
        return localised(shop, assistant.reply(
            "answer", "आवाज़ नहीं आई, फिर से बोलिए।", "I could not hear you. Please try again.", heard=""))
    try:
        return converse(shop, text)
    except (ApiError, httpx.HTTPError, ai.Unavailable) as exc:
        # The words were heard, so hand them back instead of making the shopkeeper repeat them.
        status, detail = sarvam_message(exc)
        return JSONResponse({"detail": detail, "heard": text}, status)


@app.post("/api/assistant/message")
def message(shop: Shop, body: Text):
    return converse(shop, body.text)


@app.post("/api/actions/confirm")
def confirm(shop: Shop, body: ActionId):
    reply = localised(shop, assistant.confirm(shop, body.id))
    return remember(shop, LANGUAGES[language_of(shop)][2], reply)


@app.post("/api/actions/cancel")
def cancel(shop: Shop, body: ActionId):
    reply = localised(shop, assistant.cancel(shop, body.id))
    return remember(shop, LANGUAGES[language_of(shop)][3], reply)


# The bridge: the customer agrees to an entry in their own language

@app.post("/api/transactions/{transaction_id}/ask-customer")
def ask_customer(shop: Shop, transaction_id: int, body: Language):
    reply = agreement.ask(shop, transaction_id, body.language)
    return remember(shop, None, reply if "say_language" in reply else localised(shop, reply))


@app.post("/api/transactions/{transaction_id}/customer-voice")
def customer_voice(shop: Shop, transaction_id: int, audio: UploadFile = File(),
                   seconds: float = Form(default=MAX_SECONDS, gt=0, le=MAX_SECONDS)):
    # The language is known here, which helps with an answer of one short word.
    text = hear(shop, audio, seconds, agreement.language(shop, transaction_id))
    reply = localised(shop, agreement.hear(shop, transaction_id, text))
    return {**remember(shop, text, reply, "customer"), "heard": text}


@app.post("/api/transactions/{transaction_id}/customer-answer")
def customer_answer(shop: Shop, transaction_id: int, body: Agreed):
    """The customer tapped yes or no instead of speaking."""
    yes, no = agreement.buttons(agreement.language(shop, transaction_id))
    said = yes if body.agreed else no
    reply = localised(shop, agreement.answer(shop, transaction_id, body.agreed, f"Tapped {said}"))
    return {**remember(shop, said, reply, "customer"), "heard": said}


@app.post("/api/speak")
def speak(shop: Shop, body: Speech):
    return Response(ai.speak(body.text, body.language), media_type="audio/wav")


# Reading the records

@app.get("/api/state")
def state(shop: Shop):
    """Everything the home screen shows, in one call."""
    with session() as s:
        id_ = shop.business_id
        return {"customers": ledger.customers(s, id_), "products": ledger.products(s, id_),
                "recent": ledger.transactions(s, id_, limit=6), "today": ledger.daily_report(s, id_),
                "costs": [{"code": code, "name": en, "name_hi": hi}
                          for code, (hi, en) in ledger.COSTS.items()],
                "language": s.get(User, shop.user_id).preferred_language,
                "languages": [{"code": code, "name": name, "yes": yes, "no": no}
                              for code, (name, _, yes, no) in LANGUAGES.items()]}


@app.get("/api/products")
def products(shop: Shop):
    with session() as s:
        return ledger.products(s, shop.business_id)


@app.get("/api/customers")
def customers(shop: Shop):
    with session() as s:
        return ledger.customers(s, shop.business_id)


@app.get("/api/transactions")
def transactions(shop: Shop, customer_id: Optional[int] = None,
                 type: Optional[Literal["add_stock", "sale", "credit_sale", "repayment", "expense"]] = None,
                 limit: int = Query(default=50, ge=1, le=200)):
    with session() as s:
        return ledger.transactions(s, shop.business_id, limit, customer_id, type)


@app.post("/api/transactions/{transaction_id}/undo")
def undo(shop: Shop, transaction_id: int):
    """Asks for a yes, like any other change. Nothing is undone until it is confirmed."""
    return remember(shop, None, localised(shop, assistant.undo(shop, transaction_id)))


def written(shop, said, reply):
    """Show a typed entry in the conversation, beside the spoken ones."""
    said = said and said[0 if language_of(shop) == "hi-IN" else 1]
    return {**remember(shop, said, localised(shop, reply)), "heard": said or ""}


@app.post("/api/customers/{customer_id}/paid")
def customer_paid(shop: Shop, customer_id: int, body: Paid):
    return written(shop, *assistant.paid(shop, customer_id, **body.model_dump()))


@app.post("/api/transactions/{transaction_id}/change")
def change_entry(shop: Shop, transaction_id: int, body: Change):
    """The old entry is undone, not overwritten, and the customer can be asked again."""
    return written(shop, *assistant.change(shop, transaction_id, **body.model_dump()))


@app.post("/api/stock")
def add_stock(shop: Shop, body: StockIn):
    return written(shop, *assistant.stock_in(shop, **body.model_dump()))


@app.post("/api/costs")
def add_cost(shop: Shop, body: Cost):
    """A cost typed on the dashboard. Pressing Add is the yes, so it is saved at once."""
    today = datetime.now(IST).date()
    if body.day and not today - timedelta(days=366) <= body.day <= today:
        raise HTTPException(422, "Choose a date in the last year, not in the future.")
    if body.category == "other" and not body.name:
        raise HTTPException(422, "Write what the cost was for.")
    action = {"type": "expense", "amount": body.amount, "cost_category": body.category,
              "cost_name": body.name or None, "cost_name_hi": body.name or None}
    if body.day and body.day != today:
        action["day"] = body.day.isoformat()
    with session() as s:
        t = ledger.post(s, shop.business_id, shop.user_id, action, "Typed on the dashboard")
        return ledger.transactions(s, shop.business_id, transaction_id=t.id)[0]


@app.post("/api/shop")
def shop_settings(shop: Shop, body: ShopSettings):
    with session() as s:
        s.get(Business, shop.business_id).makes_goods = body.makes_goods
    return {"ok": True}


@app.get("/api/reports/daily")
def daily(shop: Shop, day: Optional[date] = None):
    with session() as s:
        return ledger.daily_report(s, shop.business_id, day)


@app.get("/api/reports/low-stock")
def low_stock(shop: Shop):
    with session() as s:
        return ledger.low_stock(s, shop.business_id)


@app.get("/api/reports/{period}")
def period_report(shop: Shop, period: Literal["today", "week", "month", "year"],
                  offset: int = Query(default=0, ge=-60, le=0)):
    """Sales, profit, credit and repayments. Offset -1 is the period before this one."""
    with session() as s:
        return reports.report(s, shop.business_id, period, offset)


@app.post("/api/reports/{period}/read")
def read_report(shop: Shop, period: Literal["today", "week", "month", "year"],
                offset: int = Query(default=0, ge=-60, le=0)):
    """The report's summary in the shopkeeper's language, ready to be spoken."""
    r = period_report(shop, period, offset)
    return localised(shop, assistant.reply("answer", r["say"], r["say_en"]))


@app.post("/api/demo/sample-year")
def sample_year(shop: Shop):
    """Add a made-up year of entries, so the reports have something to show."""
    with session() as s:
        ledger.add_sample_year(s, shop.business_id, shop.user_id)
    return {"ok": True}


@app.get("/api/audit")
def audit(shop: Shop, limit: int = Query(default=50, ge=1, le=200)):
    with session() as s:
        return ledger.audit(s, shop.business_id, limit)


@app.get("/api/credits")
def credits(shop: Shop):
    """Our own estimate of Sarvam credits used today, against the daily limit."""
    return ai.spent_today()


@app.post("/api/reset")
def reset(shop: Shop):
    with session() as s:
        ledger.reset(s, shop.business_id, shop.user_id)
        s.get(ConversationSession, shop.id).open_question = None
    return {"ok": True}


@app.get("/api/health")
def health():
    with session() as s:
        s.execute(select(1))
    return {"ok": True}


FRONTEND = config.ROOT / "frontend"
CHECK_FIRST = {"Cache-Control": "no-cache"}  # An update to the screen shows at once.
# Windows can list the wrong type for these, and browsers then ignore the file.
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("text/javascript", ".js")


@app.get("/")
def index():
    return FileResponse(FRONTEND / "index.html", headers=CHECK_FIRST)


class Screen(StaticFiles):
    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers.update(CHECK_FIRST)
        return response


app.mount("/static", Screen(directory=FRONTEND))
