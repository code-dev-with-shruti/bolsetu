"""The three Sarvam calls: speech to text, understanding, text to speech."""
import base64
import json
import os
from functools import lru_cache
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from sarvamai import SarvamAI

STT_MODEL = "saaras:v4"
LLM_MODEL = "sarvam-105b-conversations"
TTS_MODEL = "bulbul:v4-flash"
TTS_SPEAKER = "aparna_hi_customer"


class Request(BaseModel):
    """What the language model may return. Anything else is rejected."""
    model_config = ConfigDict(str_strip_whitespace=True)
    intent: Literal["add_stock", "sale", "credit_sale", "repayment", "check_stock",
                    "check_balance", "daily_summary", "unclear_payment", "unsupported"]
    customer_id: Optional[int] = None
    product_id: Optional[int] = None
    quantity: Optional[float] = Field(default=None, gt=0)
    unit: Optional[str] = None
    new_item: Optional[str] = Field(default=None, max_length=40)
    new_item_hi: Optional[str] = Field(default=None, max_length=40)
    amount: Optional[int] = Field(default=None, gt=0)


RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": list(Request.model_fields["intent"].annotation.__args__)},
        "customer_id": {"type": ["integer", "null"]},
        "product_id": {"type": ["integer", "null"]},
        "quantity": {"type": ["number", "null"]},
        "unit": {"type": ["string", "null"]},
        "new_item": {"type": ["string", "null"]},
        "new_item_hi": {"type": ["string", "null"]},
        "amount": {"type": ["integer", "null"]},
    },
    "required": ["intent", "customer_id", "product_id", "quantity", "unit", "new_item",
                 "new_item_hi", "amount"],
    "additionalProperties": False,
}

PROMPT = """You turn what an Indian shopkeeper says (Hindi, English or mixed) into one JSON object.

Intents:
- add_stock: goods arrived, or the shopkeeper asks to write, put or add an item in stock
  (stock mein likho, daalo, jodo, add karo). Needs quantity, unit, and product_id or a new item.
- sale: goods sold for cash. Needs product_id, quantity, unit. amount only if spoken.
- credit_sale: a customer took goods on credit (udhaar). Needs customer_id, amount.
- repayment: a customer paid back credit (udhaar chukaya, wapas kiya, jama kiya). Needs customer_id, amount.
- check_stock: asks how much of a product is left. Needs product_id.
- check_balance: asks what a customer owes. customer_id, or null for everyone together.
- daily_summary: asks about today's sales.
- unclear_payment: a customer gave money but it is not said whether it repays credit,
  for example "Ramesh ne 500 diye". Fill customer_id and amount.
- unsupported: anything else.

Rules:
- Use only ids from the lists. If a name is not in the lists, use null. Never pick a similar one.
- add_stock only: if the item is not in Products, set product_id to null, new_item to its common
  name in English letters and new_item_hi to its name in Devanagari, for example "Gud" and "गुड़".
  Its unit is kg, litre, piece or packet. Convert grams and ml. In every other case both are null.
- The words come from speech recognition, so one stray word may be wrong. Go by the rest.
- Use null for anything not said. Never guess a number.
- amount is in whole rupees. Give quantity in the product's own unit, converting grams or ml.
  If the spoken unit cannot be converted (bori, packet), return the spoken unit unchanged.
- If an earlier request is given, the new words answer a question about it. Combine the two.

Customers: {customers}
Products: {products}

Return only the JSON object."""


@lru_cache
def client():
    return SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"], timeout=30)


def transcribe(audio, filename, content_type, keyterms):
    result = client().speech_to_text.transcribe(
        file=(filename, audio, content_type), model=STT_MODEL, mode="codemix",
        language_code="unknown", keyterms=keyterms)
    return result.transcript.strip()


def understand(text, earlier, customers, products):
    system = PROMPT.format(
        customers=json.dumps([{k: c[k] for k in ("id", "name", "name_hi")} for c in customers],
                             ensure_ascii=False),
        products=json.dumps([{k: p[k] for k in ("id", "name", "name_hi", "unit")} for p in products],
                            ensure_ascii=False))
    said = f"Earlier request: {earlier}\nNew words: {text}" if earlier else text
    result = client().chat.completions(
        model=LLM_MODEL, temperature=0, max_tokens=300,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": said}],
        response_format={"type": "json_schema", "json_schema": {
            "name": "shop_request", "strict": True, "schema": RESPONSE_SCHEMA}})
    raw = result.choices[0].message.content or ""
    return Request.model_validate_json(raw[raw.find("{"):raw.rfind("}") + 1])


def speak(text):
    result = client().text_to_speech.convert(
        text=text, language_code="hi-IN", enable_preprocessing=True,
        model=TTS_MODEL, speaker=TTS_SPEAKER)
    return base64.b64decode("".join(result.audios))
