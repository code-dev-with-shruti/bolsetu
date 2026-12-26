"""The four Sarvam calls. Each returns its result and what it cost in rupees of credits.

Prices are the pay-as-you-go list prices from https://docs.sarvam.ai/api/getting-started/pricing
(checked 26 Dec 2026, before GST). They are for our own running total; Sarvam's bill is the truth.
"""
import base64
import json
from functools import lru_cache

from sarvamai import SarvamAI

from . import config
from .intents import PROMPT, RESPONSE_SCHEMA
from .languages import voice

STT_MODEL = "saaras:v4"
LLM_MODEL = "sarvam-105b-conversations"
TTS_MODEL = "bulbul:v4-flash"
TRANSLATE_MODEL = "mayura:v1"

STT_PER_SECOND = 29.40 / 3600
LLM_PER_INPUT_TOKEN = 10 / 1_000_000
LLM_PER_OUTPUT_TOKEN = 25 / 1_000_000
TTS_PER_CHARACTER = 20 / 10_000
TRANSLATE_PER_CHARACTER = 2 / 1_000


@lru_cache
def client():
    return SarvamAI(api_subscription_key=config.SARVAM_API_KEY, timeout=30)


def transcribe(audio, filename, content_type, seconds, keyterms, language="unknown"):
    result = client().speech_to_text.transcribe(
        file=(filename, audio, content_type), model=STT_MODEL, mode="codemix",
        language_code=language, keyterms=keyterms)
    return result.transcript.strip(), seconds * STT_PER_SECOND


def understand(text, question, customers, products):
    """The model's raw JSON reply. The caller validates it."""
    system = PROMPT.format(
        customers=json.dumps([{k: c[k] for k in ("id", "name", "name_hi")} for c in customers],
                             ensure_ascii=False),
        products=json.dumps([{k: p[k] for k in ("id", "name", "name_hi", "unit")} for p in products],
                            ensure_ascii=False))
    said = text
    if question:
        said = (f"Earlier request: {question['text']}\nQuestion asked: {question['asked']}\n"
                f"New words: {text}")
    result = client().chat.completions(
        model=LLM_MODEL, temperature=0, max_tokens=300,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": said}],
        response_format={"type": "json_schema", "json_schema": {
            "name": "shop_request", "strict": True, "schema": RESPONSE_SCHEMA}})
    raw = result.choices[0].message.content or ""
    usage = result.usage
    cost = (usage.prompt_tokens * LLM_PER_INPUT_TOKEN
            + usage.completion_tokens * LLM_PER_OUTPUT_TOKEN) if usage else 0.03
    return raw[raw.find("{"):raw.rfind("}") + 1], cost


def translate(text, language):
    """From English into everyday wording, keeping 0-9 digits."""
    result = client().text.translate(
        input=text, source_language_code="en-IN", target_language_code=language,
        model=TRANSLATE_MODEL, mode="modern-colloquial", numerals_format="international")
    return result.translated_text.strip(), len(text) * TRANSLATE_PER_CHARACTER


def speak(text, language):
    result = client().text_to_speech.convert(
        text=text, language_code=language, enable_preprocessing=True,
        model=TTS_MODEL, speaker=voice(language))
    return base64.b64decode("".join(result.audios)), len(text) * TTS_PER_CHARACTER
