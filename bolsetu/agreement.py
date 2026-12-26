"""The bridge between shopkeeper and customer.

After the shopkeeper saves credit or a repayment, the customer hears the same entry in their own
language and answers in it. Only a clear yes counts as agreement. A no changes no money: it marks
the entry, so the two can sort it out while both still remember.
"""
import re

from sqlalchemy import select

from . import ai, ledger
from .assistant import refused, reply, words, yes_or_no
from .db import session
from .languages import LANGUAGES
from .ledger import RecordError, inr
from .models import AuditLog, Business, Customer, CustomerAnswer, Transaction, now


# The buttons in languages.py say "no, don't". These say "no, that is not right".
NOT_RIGHT = {"kn-IN": "ಇಲ್ಲ", "ml-IN": "അല്ല", "ta-IN": "இல்லை", "te-IN": "కాదు"}


def buttons(code):
    _, _, yes, no = LANGUAGES.get(code, LANGUAGES["hi-IN"])
    return yes, NOT_RIGHT.get(code, no)


def _entry(db, shop, transaction_id):
    row = db.execute(
        select(Transaction, Customer).join(Customer, Customer.id == Transaction.customer_id)
        .where(Transaction.id == transaction_id, Transaction.business_id == shop.business_id,
               Transaction.number.is_not(None), Transaction.status == "posted")).first()
    if not row:
        raise RecordError("यह एंट्री नहीं मिली या हट चुकी है।", "That entry was not found, or it is undone.")
    return row


def _saved(db, transaction_id):
    return db.scalar(select(CustomerAnswer).where(CustomerAnswer.transaction_id == transaction_id))


def ask(shop, transaction_id, language):
    """The question for the customer, in the customer's language."""
    with session() as db:
        try:
            t, c = _entry(db, shop, transaction_id)
        except RecordError as exc:
            return refused(exc)
        row = _saved(db, t.id)
        if row and row.answer == "agreed":
            return _result(t, c, "agreed")
        owed = ledger.customer(db, shop.business_id, c.id)["balance"]
        shop_name = db.get(Business, shop.business_id).name
        if t.type == "credit_sale":
            hi = f"{c.name_hi} जी, {shop_name} में आपके नाम {inr(t.amount)} का उधार लिखा है।"
            en = f"{c.name}, {shop_name} has written {inr(t.amount)} of credit in your name."
        else:
            hi = f"{c.name_hi} जी, {shop_name} ने आपसे {inr(t.amount)} वापस मिले लिखे हैं।"
            en = f"{c.name}, {shop_name} has written that you repaid {inr(t.amount)}."
        hi += f" अब आपका कुल उधार {inr(owed)} है। क्या यह सही है?"
        en += f" You now owe {inr(owed)} in total. Is this right?"

    # Sarvam is called here, outside the database transaction.
    question = ai.in_language(reply("ask", hi, en), language)
    with session() as db:
        row = _saved(db, transaction_id)
        if not row:
            row = CustomerAnswer(transaction_id=transaction_id)
            db.add(row)
        row.language, row.asked, row.answer = question["say_language"], question["say"], None
    yes, no = buttons(question["say_language"])
    return {**question, "say_hi": hi, "customer": c.name, "customer_hi": c.name_hi,
            "transaction_id": transaction_id, "yes": yes, "no": no}


def language(shop, transaction_id):
    """The language the customer was asked in."""
    with session() as db:
        return db.scalar(
            select(CustomerAnswer.language)
            .join(Transaction, Transaction.id == CustomerAnswer.transaction_id)
            .where(Transaction.id == transaction_id,
                   Transaction.business_id == shop.business_id)) or "unknown"


def hear(shop, transaction_id, text):
    """Match the customer's words in code. Anything but a clear yes or no is asked again."""
    with session() as db:
        try:
            t, _ = _entry(db, shop, transaction_id)
        except RecordError as exc:
            return refused(exc)
    amounts = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))}
    rest = " ".join(w for w in words(text.replace("₹", " ")) if not w[0].isdigit())
    said = yes_or_no(rest)
    if said is None or (said and amounts - {float(t.amount)}):
        return reply("unclear", "साफ़ समझ नहीं आया। ग्राहक से फिर से हाँ या नहीं कहलवाइए।",
                     "That was not a clear yes or no. Please ask the customer to say it again.",
                     transaction_id=transaction_id)
    return answer(shop, transaction_id, said, text)


def answer(shop, transaction_id, agreed, heard):
    with session() as db:
        ledger.lock(db, shop.business_id)
        try:
            t, c = _entry(db, shop, transaction_id)
        except RecordError as exc:
            return refused(exc)
        row = _saved(db, t.id)
        if not row:
            return reply("refused", "पहले ग्राहक को एंट्री सुनाइए।", "Let the customer hear the entry first.")
        if row.answer is None:
            row.answer = "agreed" if agreed else "disputed"
            row.heard, row.answered_at = heard, now()
            db.add(AuditLog(business_id=shop.business_id, actor_id=shop.user_id, action=row.answer,
                            transaction_id=t.id, heard=heard, before={},
                            after={"customer": c.name, "language": row.language, "asked": row.asked}))
        return _result(t, c, row.answer)


def _result(t, c, answer_):
    if answer_ == "agreed":
        return reply("agreed", f"{c.name_hi} ने हाँ कहा। {inr(t.amount)} की एंट्री पर दोनों सहमत हैं।",
                     f"{c.name} said yes. You both agree on {inr(t.amount)}.", transaction_id=t.id)
    return reply("disputed",
                 f"{c.name_hi} ने नहीं कहा। {inr(t.amount)} की एंट्री अभी वैसी ही है। बात करके सही कीजिए।",
                 f"{c.name} said no. The {inr(t.amount)} entry has not changed. Talk, then keep or undo it.",
                 transaction_id=t.id)
