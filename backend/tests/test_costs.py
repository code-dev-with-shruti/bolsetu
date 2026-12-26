"""Rent, staff and other running costs, and what is left after them."""
from datetime import datetime, timedelta

from bolsetu.models import IST


def test_cost_by_voice_needs_yes(phone):
    reply = phone.say("dukaan ka kiraya 5000 diya")
    assert reply["say_en"] == "Record a cost of ₹5,000 for Shop rent?"
    assert phone.get("/api/reports/month").json()["totals"]["expenses"] == 0
    assert phone.say("haan")["say_en"] == "Saved. Costs this month are now ₹5,000."


def test_profit_after_costs(phone):
    phone.confirm(phone.say("10 kilo chawal becha"))  # 120 profit on goods.
    phone.post("/api/costs", json={"category": "electricity", "amount": 100}).raise_for_status()
    r = phone.get("/api/reports/month").json()
    assert (r["totals"]["profit"], r["totals"]["expenses"], r["totals"]["net_profit"]) == (120, 100, 20)
    assert "After costs of ₹100, you keep ₹20." in r["say_en"]
    phone.post("/api/costs", json={"category": "other", "name": "Fan repair", "amount": 50})
    r = phone.get("/api/reports/month").json()
    assert "a loss of ₹30" in r["say_en"]
    assert [c["name"] for c in r["costs"]] == ["Electricity", "Other: Fan repair"]


def test_other_cost_needs_a_name(phone):
    assert phone.post("/api/costs", json={"category": "other", "amount": 50}).status_code == 422
    assert phone.say("kharcha 200")["status"] == "question"


def test_cost_on_an_earlier_day(phone):
    today = datetime.now(IST).date()
    body = {"category": "rent", "amount": 700, "day": (today - timedelta(days=40)).isoformat()}
    saved = phone.post("/api/costs", json=body).json()
    assert saved["created_at"].startswith(body["day"])
    assert phone.get("/api/reports/month").json()["totals"]["expenses"] == 0
    for days in (-1, 400):
        body["day"] = (today - timedelta(days=days)).isoformat()
        assert phone.post("/api/costs", json=body).status_code == 422


def test_cost_can_be_undone(phone):
    phone.confirm(phone.say("bijli ka bill 900 diya"))
    reply = phone.say("pichli entry hatao")
    assert reply["say_en"] == "Undo entry 1: Electricity, cost ₹900?"
    assert phone.confirm(reply)["say_en"] == "Undone. Costs this month are now ₹0."


def test_takings_without_an_item(phone):
    reply = phone.say("2000 ki bikri likho")
    assert phone.confirm(reply)["say_en"] == "Saved. Today's sales are now ₹2,000."
    assert phone.get("/api/reports/today").json()["totals"]["sales_without_cost"] == 2000
    assert phone.confirm(phone.say("pichli entry hatao"))["status"] == "saved"


def test_a_stall_that_makes_its_goods(phone):
    phone.post("/api/shop", json={"makes_goods": True}).raise_for_status()
    phone.confirm(phone.say("2000 ki bikri likho"))
    phone.post("/api/costs", json={"category": "supplies", "name": "Milk", "amount": 600})
    totals = phone.get("/api/reports/today").json()["totals"]
    assert (totals["profit"], totals["net_profit"], totals["sales_without_cost"]) == (2000, 1400, 0)


def test_an_unknown_item_is_still_asked_about(phone):
    assert phone.say("2 kilo gud becha 100 rupaye")["status"] == "question"
