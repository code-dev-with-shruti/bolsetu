"""The only shapes a spoken request may take. Anything else from the model is rejected."""
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

Intent = Literal["add_stock", "sale", "credit_sale", "repayment", "check_stock", "check_balance",
                 "report", "expense", "low_stock", "undo_last", "unclear_payment", "unsupported"]


class Request(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    intent: Intent
    customer_id: Optional[int] = None
    new_customer: Optional[str] = Field(default=None, max_length=40)
    new_customer_hi: Optional[str] = Field(default=None, max_length=40)
    product_id: Optional[int] = None
    new_item: Optional[str] = Field(default=None, max_length=40)
    new_item_hi: Optional[str] = Field(default=None, max_length=40)
    quantity: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)
    unit: Optional[str] = None
    amount: Optional[int] = Field(default=None, gt=0)
    cost_category: Optional[Literal["rent", "stall", "staff", "electricity", "water", "supplies",
                                    "transport", "other"]] = None
    cost_name: Optional[str] = Field(default=None, max_length=40)
    cost_name_hi: Optional[str] = Field(default=None, max_length=40)
    period: Optional[Literal["today", "week", "month", "year"]] = None


_TYPES = {"intent": {"type": "string", "enum": list(Intent.__args__)},
          "customer_id": {"type": ["integer", "null"]}, "product_id": {"type": ["integer", "null"]},
          "quantity": {"type": ["number", "null"]}, "amount": {"type": ["integer", "null"]},
          "cost_category": {"enum": ["rent", "stall", "staff", "electricity", "water", "supplies",
                                     "transport", "other", None]},
          "period": {"enum": ["today", "week", "month", "year", None]}}

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {name: _TYPES.get(name, {"type": ["string", "null"]})
                   for name in Request.model_fields},
    "required": list(Request.model_fields),
    "additionalProperties": False,
}

PROMPT = """You turn what an Indian shopkeeper says (any Indian language, English or a mix) into one JSON object.

Intents:
- add_stock: goods arrived, or the shopkeeper asks to write, put or add an item in stock
  (stock mein likho, daalo, jodo, add karo). Needs quantity, unit, and product_id or a new item.
  amount is the total paid for these goods, only if spoken. If a price per unit is spoken, multiply.
- sale: goods sold for cash. Needs product_id, quantity, unit. amount only if spoken. If only a total
  is given with no item (aaj 2000 ki bikri likho), fill amount alone.
- expense: money spent on running the shop, not on goods to sell again. Needs amount and cost_category:
  rent (kiraya), stall (thela or footpath charge), staff (tankhwah, mazdoori), electricity (bijli),
  water (paani), supplies (raw materials for things the shop makes, bags, packing), transport (bhaada,
  petrol), other. For staff, supplies and other, also give cost_name in English letters and
  cost_name_hi in Devanagari if a person or thing is named, for example "Repair" and "मरम्मत".
- credit_sale: a customer took goods on credit (udhaar). Needs a customer, and amount or a product.
  Fill product_id, quantity and unit if goods are named.
- repayment: a customer paid back credit (udhaar chukaya, wapas kiya, jama kiya). Needs customer_id, amount.
- check_stock: asks how much of a product is left. Needs product_id.
- check_balance: asks what a customer owes. customer_id, or null for everyone together.
- report: asks about sales, costs, earnings or profit (bikri, kharcha, kamai, munafa) over a period. period is
  today, week, month or year, and today if not said. In every other case period is null.
- low_stock: asks what is running out or needs to be ordered.
- undo_last: asks to remove or cancel the last saved entry (pichli entry hatao, galat likh diya).
- unclear_payment: a customer gave money but it is not said whether it repays credit,
  for example "Ramesh ne 500 diye". Fill customer_id and amount.
- unsupported: anything else.

Rules:
- Use only ids from the lists. If a name is not in the lists, use null. Never pick a similar one.
- add_stock and sale only: if a named item is not in Products, set product_id to null, new_item to its common
  name in English letters and new_item_hi to its name in Devanagari, for example "Gud" and "गुड़".
  Its unit is kg, litre, piece or packet. Convert grams and ml. In every other case both are null.
- If a customer is named who is not in Customers, set customer_id to null, new_customer to the name
  in English letters and new_customer_hi to it in Devanagari. In every other case both are null.
- The words come from speech recognition, so one stray word may be wrong. Go by the rest.
- Use null for anything not said. Never guess a number.
- amount is in whole rupees. Give quantity in the product's own unit, converting grams or ml.
  If the spoken unit cannot be converted (bori, packet), return the spoken unit unchanged.
- If an earlier request is given, the new words answer the question or correct it. Combine the two,
  and where they differ use the new words.

Customers: {customers}
Products: {products}

Return only the JSON object, on one line, with no spaces or line breaks between fields."""
