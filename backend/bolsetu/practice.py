"""Practice mode: keyword matching in place of the language model.

It understands plainly typed Hinglish such as "Ramesh ne 500 ka udhaar liya", which is enough to
work on the app and run the tests without spending credits. It is not used in live mode.
"""
import re

from .intents import Request

UNIT = r"(kg|kilo|kilos|litre|liter|packet|packets|piece|pieces)"
COSTS = {"rent": "kiraya|rent", "stall": "thela|thele|stall", "staff": "tankhwah|salary|staff",
         "electricity": "bijli|electricity", "water": "paani|pani|water",
         "supplies": "kachcha|raw|packing", "transport": "bhaada|petrol|transport"}
ALIASES = {"rice": "chawal", "sugar": "cheeni", "oil": "tel", "tea": "chai"}


def _has(text, words):
    return re.search(rf"\b({words})\b", text) is not None


def _named(text, rows):
    for row in rows:
        name = row["name"].lower()
        if _has(text, re.escape(name)) or row["name_hi"] in text or (
                name in ALIASES and _has(text, ALIASES[name])):
            return row["id"]
    return None


def understand(text, question, customers, products):
    new = text.lower()
    text = f"{question['text']} {text}".lower() if question else new
    customer_id, product_id = _named(text, customers), _named(text, products)

    quantities = re.findall(rf"(\d+(?:\.\d+)?)\s*{UNIT}\b", text)
    quantity, unit = (float(quantities[-1][0]), quantities[-1][1]) if quantities else (None, None)
    amounts = re.findall(r"(?<![\d.])\d+(?![\d.])", re.sub(rf"\d+(\.\d+)?\s*{UNIT}\b", " ", text))
    amount = int(amounts[-1]) if amounts else None

    fields = dict(customer_id=customer_id, product_id=product_id, quantity=quantity, unit=unit,
                  amount=amount or None)
    person = re.search(r"\b([a-z]+) (?:ne|ka|ki|ko)\b", text)
    named_new = person.group(1).capitalize() if person and not customer_id and not product_id else None

    if _has(text, "hatao|hata|undo|galat"):
        return Request(intent="undo_last")
    asking = _has(text, "kitna|kitni|kitne|how much")
    cost = next((c for c, w in COSTS.items() if _has(text, w)), None)
    if not asking and (cost or _has(text, "kharcha|kharch")):
        thing = re.search(r"\b([a-z]+) (?:par|ka|mein)\b", text)
        name = thing.group(1).capitalize() if thing and not cost else None
        return Request(intent="expense", cost_category=cost or "other", cost_name=name, amount=amount)
    if _has(text, "khatam|kam|low|order"):
        return Request(intent="low_stock")
    if _has(text, "aaj|today|munafa|bikri|kamai|profit|sales") and not _has(text, "likho"):
        period = ("year" if _has(text, "saal|year") else "month" if _has(text, "mahine|mahina|month")
                  else "week" if _has(text, "hafte|hafta|week") else "today")
        return Request(intent="report", period=period)
    if asking:
        if product_id:
            return Request(intent="check_stock", product_id=product_id)
        return Request(intent="check_balance", customer_id=customer_id)
    if _has(new, "chukaya|chukaye|wapas|jama|repaid|udhaar chuka"):
        return Request(intent="repayment", new_customer=named_new, **fields)
    if _has(text, "udhaar|udhar|credit"):
        return Request(intent="credit_sale", new_customer=named_new, **fields)
    if _has(text, "diye|diya|gave|paid"):
        return Request(intent="unclear_payment", new_customer=named_new, **fields)
    if _has(text, "becha|beche|bika|sold|bikri"):
        item = re.search(rf"{UNIT} ([a-z]+)", text)
        name = item.group(2).capitalize() if item and not product_id else None
        return Request(intent="sale", new_item=name, **fields)
    if _has(text, "aaya|aaye|daalo|dalo|stock|add"):
        item = re.search(rf"{UNIT} ([a-z]+)", text)
        name = item.group(2).capitalize() if item and not product_id else None
        return Request(intent="add_stock", new_item=name, **fields)
    return Request(intent="unsupported")
