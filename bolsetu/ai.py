"""Everything that can spend Sarvam credits goes through here.

Each call checks the daily limit first and is written to the credit_use table afterwards.
In practice mode nothing in this module contacts Sarvam.
"""
import hashlib
from datetime import datetime, time, timezone

from sqlalchemy import func, select

from . import config, practice, sarvam
from .db import session
from .intents import Request
from .models import IST, CreditUse


class Unavailable(Exception):
    """Sarvam was deliberately not called. The message says why."""


def spent_today():
    start = datetime.combine(datetime.now(IST).date(), time(), IST)
    with session() as db:
        rows = db.execute(
            select(CreditUse.kind, func.count(), func.sum(CreditUse.credits))
            .where(CreditUse.created_at >= start.astimezone(timezone.utc).replace(tzinfo=None))
            .group_by(CreditUse.kind)).all()
    return {"mode": config.MODE, "daily_limit": config.DAILY_CREDIT_LIMIT,
            "spent_today": round(sum(r[2] for r in rows), 4),
            "calls": {kind: {"count": count, "credits": round(cost, 4)} for kind, count, cost in rows}}


def _spend(kind, call, *args):
    if config.MODE != "live":
        raise Unavailable("Practice mode is on, so Sarvam is not called and no credits are used.")
    if not config.SARVAM_API_KEY:
        raise Unavailable("SARVAM_API_KEY is missing. Add it to the .env file.")
    if spent_today()["spent_today"] >= config.DAILY_CREDIT_LIMIT:
        raise Unavailable(f"Today's limit of {config.DAILY_CREDIT_LIMIT:g} credits is used up. "
                          "Raise DAILY_CREDIT_LIMIT in .env to continue.")
    result, cost = call(*args)
    with session() as db:
        db.add(CreditUse(kind=kind, credits=cost))
    return result


def transcribe(audio, filename, content_type, seconds, keyterms):
    return _spend("speech_to_text", sarvam.transcribe, audio, filename, content_type, seconds, keyterms)


def understand(text, question, customers, products):
    if config.MODE == "practice":
        return practice.understand(text, question, customers, products)
    raw = _spend("understanding", sarvam.understand, text, question, customers, products)
    return Request.model_validate_json(raw)


def speak(text):
    """Speech is saved on disk, so hearing the same sentence again costs nothing."""
    key = hashlib.sha256(f"{sarvam.TTS_MODEL}|{sarvam.TTS_SPEAKER}|{text}".encode()).hexdigest()
    path = config.SPEECH_CACHE / f"{key}.wav"
    if path.exists():
        return path.read_bytes()
    audio = _spend("text_to_speech", sarvam.speak, text)
    path.parent.mkdir(exist_ok=True)
    partial = path.with_suffix(".tmp")
    partial.write_bytes(audio)
    partial.replace(path)
    return audio
