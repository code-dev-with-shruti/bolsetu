"""Everything that can spend Sarvam credits goes through here.

Each call checks the daily limit first and is written to the credit_use table afterwards.
In practice mode nothing in this module contacts Sarvam.
"""
import hashlib
import logging
import re
from contextvars import ContextVar
from datetime import datetime, time, timezone

import httpx
from pydantic import ValidationError
from sarvamai.core.api_error import ApiError
from sqlalchemy import func, select, update

from . import config, practice, sarvam
from .db import session
from .intents import Request
from .languages import voice
from .models import IST, CreditUse, Translation, VisitorCredit

log = logging.getLogger("uvicorn.error")
visitor = ContextVar("visitor", default=None)  # Set for each request in api.py.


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
        log.warning("DAILY_CREDIT_LIMIT of %g credits is used up.", config.DAILY_CREDIT_LIMIT)
        raise Unavailable("Today's Sarvam limit is used up, so BolSetu cannot listen or speak until midnight. "
                          "Your khata is safe, and you can still add entries with the buttons.")
    who = (visitor.get(), datetime.now(IST).date()) if config.VISITOR_CREDIT_LIMIT and visitor.get() else None
    if who:
        with session() as db:
            used = db.get(VisitorCredit, who)
        if used and used.credits >= config.VISITOR_CREDIT_LIMIT:
            raise Unavailable("You have used today's free turns on this demo. Your khata is safe, and you "
                              "can still add entries with the buttons.")
    result, cost = call(*args)
    with session() as db:
        db.add(CreditUse(kind=kind, credits=cost))
        if who and not db.execute(update(VisitorCredit).where(
                VisitorCredit.visitor == who[0], VisitorCredit.day == who[1])
                .values(credits=VisitorCredit.credits + cost)).rowcount:
            db.merge(VisitorCredit(visitor=who[0], day=who[1], credits=cost))
    return result


def transcribe(audio, filename, content_type, seconds, keyterms, language="unknown"):
    return _spend("speech_to_text", sarvam.transcribe, audio, filename, content_type, seconds, keyterms,
                  language)


def understand(text, question, customers, products):
    if config.MODE == "practice":
        return practice.understand(text, question, customers, products)
    ask = text, question, customers, products
    try:
        return Request.model_validate_json(_spend("understanding", sarvam.understand, *ask))
    except ValidationError:  # Now and then the model's reply is cut short. A second try is enough.
        return Request.model_validate_json(_spend("understanding", sarvam.understand, *ask))


def in_language(reply, language):
    """The reply with `say` in the shopkeeper's language.

    A translation is used only if every number survived it. Otherwise, or if Sarvam cannot be
    reached, the shopkeeper gets the English sentence instead of a wrong or missing one.
    """
    if language == "hi-IN":
        return {**reply, "say_language": "hi-IN"}
    english = reply["say_en"]
    text = english if language == "en-IN" else _translation(english, language)
    if text is None:
        text, language = english, "en-IN"
    return {**reply, "say": text, "say_language": language}


def _translation(english, language):
    key = hashlib.sha256(f"{sarvam.TRANSLATE_MODEL}|{language}|{english}".encode()).hexdigest()
    with session() as db:
        saved = db.get(Translation, key)
    if saved:
        return saved.text
    try:
        text = _spend("translation", sarvam.translate, english, language)
    except (Unavailable, ApiError, httpx.HTTPError) as exc:
        log.warning("Reply not translated: %s", exc)
        return None
    if _numbers(text) != _numbers(english):
        log.warning("Translation to %s changed a number, so it was not used.", language)
        return None
    with session() as db:
        db.merge(Translation(key=key, text=text))
    return text


def _numbers(text):
    return sorted(re.findall(r"\d+(?:\.\d+)?", text.replace(",", "")))


def speak(text, language):
    """Speech is saved on disk, so hearing the same sentence again costs nothing."""
    key = hashlib.sha256(f"{sarvam.TTS_MODEL}|{voice(language)}|{language}|{text}".encode()).hexdigest()
    path = config.SPEECH_CACHE / f"{key}.wav"
    if path.exists():
        return path.read_bytes()
    audio = _spend("text_to_speech", sarvam.speak, text, language)
    path.parent.mkdir(exist_ok=True)
    partial = path.with_suffix(".tmp")
    partial.write_bytes(audio)
    partial.replace(path)
    return audio
