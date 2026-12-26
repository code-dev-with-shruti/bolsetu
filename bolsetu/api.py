"""The web API."""
import hashlib
import logging
import secrets
from datetime import date
from typing import Annotated, Literal, Optional

import httpx
from fastapi import Cookie, Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sarvamai.core.api_error import ApiError
from sqlalchemy import select

from . import ai, assistant, config, db, ledger
from .db import session
from .models import ConversationSession

log = logging.getLogger("uvicorn.error")
COOKIE = "bolsetu_session"
MAX_AUDIO_BYTES = 2_000_000
MAX_SECONDS = 30  # The longest recording Sarvam's direct speech API takes.

db.init()
app = FastAPI(title="BolSetu", description="Voice-first khata for small shops.")


class Text(BaseModel):
    text: str = Field(min_length=1, max_length=500)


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
    if not find_session(bolsetu_session):
        token = secrets.token_urlsafe(32)
        with session() as s:
            shop, user = ledger.create_demo_shop(s)
            s.add(ConversationSession(token_hash=hashlib.sha256(token.encode()).hexdigest(),
                                      user_id=user.id, business_id=shop.id))
        response.set_cookie(COOKIE, token, max_age=30 * 24 * 3600, httponly=True, samesite="lax",
                            secure=config.SECURE_COOKIE)
    return {"ok": True, "mode": config.MODE}


# Talking

@app.post("/api/voice/transcribe")
def transcribe(shop: Shop, audio: UploadFile = File(),
               seconds: float = Form(default=MAX_SECONDS, gt=0, le=MAX_SECONDS)):
    data = audio.file.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "That recording is too long. Keep it under 30 seconds.")
    with session() as s:
        rows = ledger.customers(s, shop.business_id) + ledger.products(s, shop.business_id)
    text = ai.transcribe(data, audio.filename, audio.content_type, seconds,
                         [r["name_hi"] for r in rows][:50])
    return {"text": text}


@app.post("/api/assistant/voice")
def voice(shop: Shop, audio: UploadFile = File(),
          seconds: float = Form(default=MAX_SECONDS, gt=0, le=MAX_SECONDS)):
    text = transcribe(shop, audio, seconds)["text"]
    if not text:
        return assistant.reply("answer", "आवाज़ नहीं आई, फिर से बोलिए।",
                               "I could not hear you. Please try again.", heard="")
    try:
        return {**assistant.handle(shop, text), "heard": text}
    except (ApiError, httpx.HTTPError, ai.Unavailable) as exc:
        # The words were heard, so hand them back instead of making the shopkeeper repeat them.
        status, detail = sarvam_message(exc)
        return JSONResponse({"detail": detail, "heard": text}, status)


@app.post("/api/assistant/message")
def message(shop: Shop, body: Text):
    return {**assistant.handle(shop, body.text), "heard": body.text}


@app.post("/api/actions/confirm")
def confirm(shop: Shop, body: ActionId):
    return assistant.confirm(shop, body.id)


@app.post("/api/actions/cancel")
def cancel(shop: Shop, body: ActionId):
    return assistant.cancel(shop, body.id)


@app.post("/api/speak")
def speak(shop: Shop, body: Text):
    return Response(ai.speak(body.text), media_type="audio/wav")


# Reading the records

@app.get("/api/state")
def state(shop: Shop):
    """Everything the home screen shows, in one call."""
    with session() as s:
        id_ = shop.business_id
        return {"customers": ledger.customers(s, id_), "products": ledger.products(s, id_),
                "recent": ledger.transactions(s, id_, limit=6), "today": ledger.daily_report(s, id_)}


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
                 type: Optional[Literal["add_stock", "sale", "credit_sale", "repayment"]] = None,
                 limit: int = Query(default=50, ge=1, le=200)):
    with session() as s:
        return ledger.transactions(s, shop.business_id, limit, customer_id, type)


@app.post("/api/transactions/{transaction_id}/undo")
def undo(shop: Shop, transaction_id: int):
    """Asks for a yes, like any other change. Nothing is undone until it is confirmed."""
    return assistant.undo(shop, transaction_id)


@app.get("/api/reports/daily")
def daily(shop: Shop, day: Optional[date] = None):
    with session() as s:
        return ledger.daily_report(s, shop.business_id, day)


@app.get("/api/reports/low-stock")
def low_stock(shop: Shop):
    with session() as s:
        return ledger.low_stock(s, shop.business_id)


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


@app.get("/")
def index():
    return FileResponse(config.ROOT / "static" / "index.html")
