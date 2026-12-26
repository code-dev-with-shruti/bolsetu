"""Week, month and year reports, and where profit comes from."""
from datetime import date, datetime

import pytest
from sqlalchemy import select, update

from bolsetu import reports
from bolsetu.db import session
from bolsetu.models import IST, Business, Transaction


def test_profit_uses_the_buying_price(phone):
    phone.confirm(phone.say("5 kilo chawal becha"))  # Sells at 60, bought at 48.
    r = phone.get("/api/reports/today").json()
    assert r["totals"]["sales"] == 300 and r["totals"]["profit"] == 60
    assert r["products"][0]["name"] == "Rice" and r["products"][0]["quantity"] == 5


def test_buying_price_is_an_average_and_old_sales_keep_theirs(phone):
    phone.confirm(phone.say("5 kilo chawal becha"))
    phone.confirm(phone.say("40 kilo chawal aaya 2400 rupaye"))  # 40 at 48 and 40 at 60.
    rice = phone.get("/api/products").json()[0]
    assert rice["cost"] == 54
    assert phone.get("/api/reports/today").json()["totals"]["profit"] == 60
    phone.confirm(phone.say("pichli entry hatao"))
    assert phone.get("/api/products").json()[0]["cost"] == 48


def test_sales_with_no_buying_price_are_left_out_and_said_so(phone):
    phone.confirm(phone.say("Ramesh ne 500 ka udhaar liya"))
    phone.say("5 kilo gud stock mein daalo")
    phone.confirm(phone.say("pata nahi"))
    phone.confirm(phone.say("1 kilo gud becha 60 rupaye"))
    r = phone.get("/api/reports/week").json()
    assert r["totals"]["profit"] == 0 and r["totals"]["sales_without_cost"] == 560
    assert "leaves out ₹560" in r["say_en"]
    assert r["products"][0]["cost_known"] is False


def test_undone_entries_do_not_count(phone):
    phone.confirm(phone.say("5 kilo chawal becha"))
    phone.confirm(phone.say("pichli entry hatao"))
    r = phone.get("/api/reports/year").json()
    assert r["totals"]["sales"] == 0 and r["totals"]["profit"] == 0


def test_asking_by_voice(phone):
    phone.confirm(phone.say("5 kilo chawal becha"))
    assert phone.say("is mahine kitna munafa hua")["say_en"] == (
        "This month: sales ₹300, profit on goods ₹60. Credit given ₹0, repaid ₹0.")


@pytest.mark.parametrize("period, offset, expected", [
    ("week", 0, (date(2026, 12, 21), date(2026, 12, 28))),
    ("week", -1, (date(2026, 12, 14), date(2026, 12, 21))),
    ("month", 0, (date(2026, 12, 1), date(2027, 1, 1))),
    ("month", -12, (date(2025, 12, 1), date(2026, 1, 1))),
    ("year", -1, (date(2025, 1, 1), date(2026, 1, 1))),
])
def test_periods(period, offset, expected):
    assert reports.span(period, offset, date(2026, 12, 26)) == expected


def test_days_follow_indian_time_and_match_the_total(phone):
    phone.confirm(phone.say("5 kilo chawal becha"))
    phone.confirm(phone.say("1 kilo dal becha"))
    with session() as db:  # 00:10 on Monday 21 December in India is still Sunday in UTC.
        first = db.scalar(select(Transaction).where(Transaction.number == 1))
        db.execute(update(Transaction).where(Transaction.id == first.id)
                   .values(created_at=datetime(2026, 12, 20, 18, 40)))
        db.execute(update(Transaction).where(Transaction.number == 2)
                   .values(created_at=datetime(2026, 12, 20, 18, 20)))
        shop_id = db.scalar(select(Business.id))
        r = reports.report(db, shop_id, "week", now=datetime(2026, 12, 26, 12, tzinfo=IST))
    assert r["buckets"][0]["start"] == "2026-12-21" and r["buckets"][0]["sales"] == 300
    assert r["totals"]["sales"] == 300 and r["previous"]["sales"] == 0  # Later than Saturday noon.


def test_sample_year(phone):
    before = phone.get("/api/state").json()
    phone.post("/api/demo/sample-year").raise_for_status()
    phone.post("/api/demo/sample-year").raise_for_status()  # Adding it twice changes nothing.
    after = phone.get("/api/state").json()
    assert after["products"] == before["products"] and after["customers"] == before["customers"]
    assert after["recent"] == []
    r = phone.get("/api/reports/year", params={"offset": 0}).json()
    last = phone.get("/api/reports/year", params={"offset": -1}).json()
    assert r["sample"] and r["totals"]["profit"] + last["totals"]["profit"] > 0
    for key in ("sales", "repayments", "purchases"):
        assert sum(b[key] for b in r["buckets"]) == r["totals"][key]
    phone.post("/api/reset").raise_for_status()
    assert not phone.get("/api/reports/year").json()["sample"]


def test_first_own_entry_is_number_one_after_sample(phone):
    phone.post("/api/demo/sample-year")
    phone.confirm(phone.say("5 kilo chawal becha"))
    assert phone.get("/api/transactions").json()[0]["number"] == 1


def test_a_report_with_a_loss_reads_correctly(phone):
    phone.confirm(phone.say("5 kilo chawal becha 200 rupaye"))
    assert "loss on goods ₹40" in phone.get("/api/reports/today").json()["say_en"]


def test_report_dates_are_checked(phone):
    assert phone.get("/api/reports/decade").status_code == 422
    assert phone.get("/api/reports/week?offset=1").status_code == 422
