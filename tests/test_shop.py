"""Whole conversations, from the words to the saved record."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import update

from bolsetu.assistant import yes_or_no
from bolsetu.db import session
from bolsetu.models import PendingAction, now


def test_nothing_is_saved_before_yes(phone):
    reply = phone.say("Ramesh ne 500 ka udhaar liya")
    assert reply["status"] == "confirm"
    assert phone.owed("Ramesh") == 1200
    assert phone.confirm(reply)["status"] == "saved"
    assert phone.owed("Ramesh") == 1700


def test_saying_yes_saves(phone):
    phone.say("Ramesh ne 500 ka udhaar liya")
    assert phone.say("हाँ, लिख दो।")["status"] == "saved"
    assert phone.owed("Ramesh") == 1700


def test_saying_no_cancels(phone):
    phone.say("Ramesh ne 500 ka udhaar liya")
    phone.say("nahi, mat likho")
    assert phone.say("haan")["status"] == "answer"
    assert phone.owed("Ramesh") == 1200


def test_correcting_the_amount(phone):
    phone.say("Ramesh ne 500 ka udhaar liya")
    reply = phone.say("nahi, 300 likho")
    assert reply["action"]["amount"] == 300
    phone.confirm(reply)
    assert phone.owed("Ramesh") == 1500


def test_another_question_drops_the_waiting_entry(phone):
    old = phone.say("Ramesh ne 500 ka udhaar liya")
    assert phone.say("chawal kitna bacha hai")["say_en"] == "40 kg of Rice left."
    assert phone.say("haan")["status"] == "answer"
    assert phone.confirm(old)["status"] == "refused"
    assert phone.owed("Ramesh") == 1200


def test_old_entry_expires(phone):
    reply = phone.say("Ramesh ne 500 ka udhaar liya")
    with session() as db:
        db.execute(update(PendingAction).values(created_at=now() - timedelta(minutes=6)))
    assert phone.say("haan")["status"] == "answer"
    assert phone.confirm(reply)["status"] == "refused"
    assert phone.owed("Ramesh") == 1200


def test_confirming_twice_saves_once(phone):
    reply = phone.say("Ramesh ne 500 ka udhaar liya")
    with ThreadPoolExecutor(4) as pool:
        receipts = list(pool.map(lambda _: phone.confirm(reply), range(4)))
    assert all(r == receipts[0] for r in receipts) and receipts[0]["status"] == "saved"
    assert phone.owed("Ramesh") == 1700


def test_unclear_payment_is_asked_about(phone):
    assert phone.say("Ramesh ne 500 diye")["status"] == "question"
    reply = phone.say("udhaar chukaya")
    assert reply["action"] == {"type": "repayment", "customer_id": reply["action"]["customer_id"],
                               "amount": 500}
    phone.confirm(reply)
    assert phone.owed("Ramesh") == 700


def test_cannot_repay_more_than_owed(phone):
    assert phone.say("Sunita ne 900 wapas kiya")["status"] == "refused"


def test_stock_in_and_sale(phone):
    phone.confirm(phone.say("20 kilo chawal aaya hai"))
    sale = phone.say("5 kilo chawal becha")
    assert sale["action"]["amount"] == 300
    phone.confirm(sale)
    assert phone.stock("Rice") == 55
    assert phone.get("/api/reports/daily").json()["cash_sales"] == 300


def test_cannot_sell_more_than_stock(phone):
    assert phone.say("50 kilo chawal becha")["status"] == "refused"


def test_two_entries_cannot_sell_the_same_stock(phone):
    first = phone.say("30 kilo chawal becha")
    phone.confirm(first)
    second = phone.say("10 kilo chawal becha")
    with session() as db:  # Stock changed after the read-back.
        db.execute(update(PendingAction).where(PendingAction.id == second["id"])
                   .values(action={**second["action"], "quantity": 11}))
    assert phone.confirm(second)["status"] == "refused"
    assert phone.stock("Rice") == 10


def test_small_quantities_add_up_exactly(phone):
    for _ in range(3):
        phone.confirm(phone.say("0.1 kilo gud stock mein daalo 5 rupaye"))
    reply = phone.say("0.3 kilo gud becha 20 rupaye")
    assert reply["status"] == "confirm"
    phone.confirm(reply)
    assert phone.stock("Gud") == 0


def test_new_item(phone):
    assert phone.say("5 kilo gud stock mein daalo")["status"] == "question"
    reply = phone.say("200 rupaye")
    assert reply["action"]["amount"] == 200
    assert "new item" in reply["say_en"]
    assert len(phone.get("/api/products").json()) == 5
    phone.confirm(reply)
    assert phone.stock("Gud") == 5


def test_new_customer(phone):
    reply = phone.say("Farida ne 250 ka udhaar liya")
    assert "new customer" in reply["say_en"]
    assert len(phone.get("/api/customers").json()) == 3
    phone.confirm(reply)
    assert phone.owed("Farida") == 250


def test_similar_name_is_asked_about(phone):
    reply = phone.say("Rakesh ne 250 ka udhaar liya")
    assert reply["status"] == "question" and "Is this Ramesh" in reply["say_en"]
    assert "Rakesh is a new customer" in phone.say("naya grahak")["say_en"]


def test_credit_sale_with_goods_moves_stock(phone):
    reply = phone.say("Imran ne 2 kilo cheeni udhaar liya")
    assert reply["action"]["amount"] == 90
    phone.confirm(reply)
    assert phone.owed("Imran") == 90
    assert phone.stock("Sugar") == 23


def test_undo_needs_yes_and_puts_everything_back(phone):
    phone.confirm(phone.say("Imran ne 2 kilo cheeni udhaar liya"))
    assert phone.say("pichli entry hatao")["status"] == "confirm"
    assert phone.owed("Imran") == 90
    assert phone.say("haan")["say_en"].startswith("Undone.")
    assert phone.owed("Imran") == 0 and phone.stock("Sugar") == 25
    assert phone.get("/api/transactions").json()[0]["status"] == "undone"
    assert phone.get("/api/reports/daily").json()["credit_sales"] == 0
    assert phone.say("pichli entry hatao")["say_en"] == "There is no entry to undo."


def test_undo_is_refused_when_goods_are_sold(phone):
    phone.confirm(phone.say("5 kilo gud stock mein daalo 200 rupaye"))
    phone.confirm(phone.say("3 kilo gud becha 200 rupaye"))
    stock_in = phone.get("/api/transactions?type=add_stock").json()[0]
    assert phone.post(f"/api/transactions/{stock_in['id']}/undo").json()["status"] == "refused"


def test_every_change_is_in_the_audit_log(phone):
    phone.confirm(phone.say("Ramesh ne 500 ka udhaar liya"))
    entry = phone.get("/api/audit").json()[0]
    assert entry["heard"] == "Ramesh ne 500 ka udhaar liya"
    assert entry["before"]["customer"]["balance"] == 1200
    assert entry["after"]["customer"]["balance"] == 1700


def test_low_stock_and_totals(phone):
    assert phone.say("kya khatam ho raha hai")["say_en"] == "Running low: Tea 6 packet."
    assert [p["name"] for p in phone.get("/api/reports/low-stock").json()] == ["Tea"]
    assert phone.say("kitna udhaar hai")["say_en"] == "All customers together owe ₹1,650."


def test_shops_are_separate(new_phone):
    mine, other = new_phone(), new_phone()
    reply = mine.say("Ramesh ne 500 ka udhaar liya")
    assert other.confirm(reply)["status"] == "refused"
    saved = mine.confirm(reply)
    assert other.owed("Ramesh") == 1200
    assert other.get("/api/transactions").json() == [] and other.get("/api/audit").json() == []
    other_undo = other.post(f"/api/transactions/{saved['transaction']['id']}/undo").json()
    assert other_undo["status"] == "refused"
    other.post("/api/reset")
    assert mine.owed("Ramesh") == 1700


def test_no_session_no_records(new_phone):
    stranger = new_phone()
    stranger.cookies.clear()
    assert stranger.get("/api/customers").status_code == 401


def test_reset(phone):
    phone.confirm(phone.say("Farida ne 250 ka udhaar liya"))
    phone.say("Ramesh ne 500 diye")
    phone.post("/api/reset").raise_for_status()
    assert phone.owed("Ramesh") == 1200
    assert phone.get("/api/transactions").json() == [] and len(phone.get("/api/customers").json()) == 3


@pytest.mark.parametrize("text, expected", [
    ("हाँ", True), ("haan likh do", True), ("ठीक है।", True), ("சரி", True), ("అవును", True), ("না", False), ("வேண்டாம்", False), ("OK", True), ("जी", True),
    ("नहीं", False), ("theek nahi hai", False), ("हाँ नहीं", False),
    ("haan 300 likho", None), ("nahi 300", None), ("do", None), ("Ramesh", None), ("...", None),
])
def test_yes_or_no(text, expected):
    assert yes_or_no(text) is expected
