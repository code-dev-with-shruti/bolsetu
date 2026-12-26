"""Week, month and year reports. Every number is added up from the shop's own entries."""
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select

from .ledger import customers, cost_label, has_sample, inr, num, products
from .models import IST, Business, Customer, CustomerAnswer, Product, Transaction, TransactionItem

MEASURES = ("cash_sales", "credit_sales", "repayments", "purchases", "expenses", "profit",
            "sales_without_cost")
NAMES = {"today": ("आज", "Today"), "week": ("इस हफ़्ते", "This week"),
         "month": ("इस महीने", "This month"), "year": ("इस साल", "This year")}


def span(period, offset, today):
    """First day of the period and of the one after it. Offset -1 is the period before."""
    if period == "today":
        start = today + timedelta(days=offset)
        return start, start + timedelta(days=1)
    if period == "week":
        start = today - timedelta(days=today.weekday()) + timedelta(weeks=offset)
        return start, start + timedelta(weeks=1)
    if period == "month":
        return _month(today, offset), _month(today, offset + 1)
    return date(today.year + offset, 1, 1), date(today.year + offset + 1, 1, 1)


def _month(day, offset):
    months = day.year * 12 + day.month - 1 + offset
    return date(months // 12, months % 12 + 1, 1)


def _utc(day):
    return datetime.combine(day, time(), IST).astimezone(timezone.utc).replace(tzinfo=None)


def _rows(db, shop_id, start, end):
    """(entry, item, product name) for posted entries from start up to end, both in UTC."""
    return db.execute(
        select(Transaction, TransactionItem, Product)
        .outerjoin(TransactionItem, TransactionItem.transaction_id == Transaction.id)
        .outerjoin(Product, Product.id == TransactionItem.product_id)
        .where(Transaction.business_id == shop_id, Transaction.source != "opening",
               Transaction.status == "posted", Transaction.created_at >= start,
               Transaction.created_at < end)).all()


def _add(total, t, item, makes_goods):
    if t.type in ("sale", "credit_sale"):
        total["cash_sales" if t.type == "sale" else "credit_sales"] += t.amount
        if item and item.unit_cost is not None:
            total["profit"] += t.amount - item.quantity * item.unit_cost
        elif makes_goods:  # What it cost to make is already in the shop's costs.
            total["profit"] += t.amount
        else:  # Without the item or its buying price, profit cannot be known. Say so, never guess.
            total["sales_without_cost"] += t.amount
    elif t.type == "repayment":
        total["repayments"] += t.amount
    elif t.type == "expense":
        total["expenses"] += t.amount
    else:
        total["purchases"] += t.amount or 0


def _finish(total):
    total["profit"] = round(total["profit"])
    total["sales"] = total["cash_sales"] + total["credit_sales"]
    total["net_profit"] = total["profit"] - total["expenses"]
    return total


def _empty():
    return dict.fromkeys(MEASURES, 0)


def report(db, shop_id, period, offset=0, now=None):
    now = now or datetime.now(IST)
    start, end = span(period, offset, now.date())

    if period == "year":
        starts = [date(start.year, m, 1) for m in range(1, 13)]
    else:
        starts = [start + timedelta(days=n) for n in range((end - start).days)]
    buckets = {day: _empty() for day in starts}
    total, by_product, costs, entries = _empty(), {}, {}, 0
    makes_goods = db.get(Business, shop_id).makes_goods

    for t, item, product in _rows(db, shop_id, _utc(start), _utc(end)):
        day = t.created_at.replace(tzinfo=timezone.utc).astimezone(IST).date()
        _add(total, t, item, makes_goods)
        _add(buckets[day.replace(day=1) if period == "year" else day], t, item, makes_goods)
        entries += 1
        if t.type == "expense":
            hi, en = cost_label(t)
            cost = costs.setdefault(en.casefold(), {"name": en, "name_hi": hi, "amount": 0})
            cost["amount"] += t.amount
        if product and t.type != "add_stock":
            p = by_product.setdefault(product.id, {
                "name": product.name, "name_hi": product.name_hi, "unit": product.unit,
                "quantity": 0, "sales": 0, "profit": 0, "cost_known": True})
            p["quantity"] = round(p["quantity"] + item.quantity, 3)
            p["sales"] += t.amount
            if item.unit_cost is None and not makes_goods:
                p["cost_known"] = False
            else:
                p["profit"] += t.amount - item.quantity * (item.unit_cost or 0)

    credit = dict(db.execute(
        select(CustomerAnswer.answer, func.sum(Transaction.amount))
        .join(Transaction, Transaction.id == CustomerAnswer.transaction_id)
        .where(Transaction.business_id == shop_id, Transaction.type == "credit_sale",
               Transaction.status == "posted", CustomerAnswer.answer.is_not(None),
               Transaction.created_at >= _utc(start), Transaction.created_at < _utc(end))
        .group_by(CustomerAnswer.answer)).all())

    # A period still running is compared with the same part of the one before it.
    before_start, before_end = span(period, offset - 1, now.date())
    compare_until = _utc(before_end)
    if offset == 0:
        elapsed = now.astimezone(timezone.utc).replace(tzinfo=None) - _utc(start)
        compare_until = min(compare_until, _utc(before_start) + elapsed)
    before = _empty()
    for t, item, _ in _rows(db, shop_id, _utc(before_start), compare_until):
        _add(before, t, item, makes_goods)

    _finish(total)
    for p in by_product.values():
        p["profit"] = round(p["profit"])
    say, say_en = _sentence(period, offset, start, total)
    return {
        "period": period, "offset": offset, "start": start.isoformat(),
        "end": (end - timedelta(days=1)).isoformat(), "entries": entries,
        "credit_agreed": int(credit.get("agreed") or 0),
        "totals": total, "previous": _finish(before),
        "buckets": [{"start": day.isoformat(), **_finish(b)} for day, b in buckets.items()],
        "products": sorted(by_product.values(), key=lambda p: -p["sales"]),
        "costs": sorted(costs.values(), key=lambda c: -c["amount"]), "makes_goods": makes_goods,
        "customers": sorted((c for c in customers(db, shop_id) if c["balance"]),
                            key=lambda c: -c["balance"]),
        "tips": _tips(db, shop_id, by_product.values(), total, now),
        "sample": has_sample(db, shop_id), "say": say, "say_en": say_en}


def _tips(db, shop_id, sold, total, now):
    """A few things worth acting on. Each is a plain calculation, not a model's opinion."""
    tips = []
    disputed = db.execute(
        select(Transaction, Customer).join(Customer, Customer.id == Transaction.customer_id)
        .join(CustomerAnswer, CustomerAnswer.transaction_id == Transaction.id)
        .where(Transaction.business_id == shop_id, Transaction.status == "posted",
               CustomerAnswer.answer == "disputed").order_by(Transaction.id.desc())).first()
    if disputed:
        t, c = disputed
        tips.append({
            "say": f"{c.name_hi} एंट्री {t.number}, {inr(t.amount)}, से सहमत नहीं हैं। उनसे बात कीजिए।",
            "say_en": f"{c.name} does not agree with entry {t.number}, {inr(t.amount)}. Talk to them."})
    end = now.astimezone(timezone.utc).replace(tzinfo=None)
    recent = {}
    for t, item, _ in _rows(db, shop_id, end - timedelta(days=28), end):
        if item and t.type != "add_stock":
            recent[item.product_id] = recent.get(item.product_id, 0) + item.quantity
    ending = [(p["stock"] / (recent[p["id"]] / 28), p) for p in products(db, shop_id)
              if recent.get(p["id"])]
    if ending:
        days, p = min(ending, key=lambda pair: pair[0])
        if days < 7:
            left = f"{num(p['stock'])}"
            tips.append({
                "say": f"{p['name_hi']} मँगवा लीजिए। {left} {p['unit_hi']} बचा है, जो लगभग {round(days)} दिन चलेगा।",
                "say_en": f"Order {p['name']}. {left} {p['unit']} left, about {round(days)} days at the "
                          "last four weeks' pace."})
    best = max((p for p in sold if p["profit"] > 0), key=lambda p: p["profit"], default=None)
    if best:
        tips.append({
            "say": f"सबसे ज़्यादा मुनाफ़ा {best['name_hi']} से हुआ: {inr(best['profit'])}।",
            "say_en": f"{best['name']} earned the most profit: {inr(best['profit'])}."})
    if total["sales"] and not total["expenses"]:
        tips.append({
            "say": "किराया, तनख़्वाह और बिजली का खर्च भी लिखिए, तभी असली मुनाफ़ा पता चलेगा।",
            "say_en": "Add rent, staff pay and electricity too, to see what you really keep."})
    owing = customers(db, shop_id)
    owed = sum(c["balance"] for c in owing)
    if owed:
        top = max(owing, key=lambda c: c["balance"])
        tips.append({
            "say": f"{top['name_hi']} से {inr(top['balance'])} लेने हैं। कुल बाकी उधार {inr(owed)} है।",
            "say_en": f"{top['name']} owes the most: {inr(top['balance'])} of {inr(owed)} in total."})
    gap = total["credit_sales"] - total["repayments"]
    if gap > 0:
        tips.append({
            "say": f"जितना उधार वापस आया, उससे {inr(gap)} ज़्यादा उधार दिया।",
            "say_en": f"You gave {inr(gap)} more on credit than was repaid."})
    return tips


def _sentence(period, offset, start, t):
    hi, en = NAMES[period]
    if offset:
        stamp = str(start.year) if period == "year" else start.strftime(
            "%m/%Y" if period == "month" else "%d/%m/%Y")
        hi, en = f"{stamp} में", f"In {stamp}" if period != "week" else f"In the week of {stamp}"
    if not any(t[k] for k in ("sales", "repayments", "purchases", "expenses")):
        return f"{hi} कोई एंट्री नहीं है।", f"{en}: no entries."
    word_hi, word_en = ("घाटा", "loss") if t["profit"] < 0 else ("मुनाफ़ा", "profit")
    say = f"{hi} बिक्री {inr(t['sales'])} और सामान पर {word_hi} {inr(abs(t['profit']))} है। "
    say_en = f"{en}: sales {inr(t['sales'])}, {word_en} on goods {inr(abs(t['profit']))}. "
    if t["expenses"]:
        net = inr(abs(t["net_profit"]))
        say += (f"खर्च {inr(t['expenses'])} घटाकर " +
                (f"{net} का घाटा है। " if t["net_profit"] < 0 else f"{net} बचे। "))
        say_en += (f"After costs of {inr(t['expenses'])}, " +
                   (f"a loss of {net}. " if t["net_profit"] < 0 else f"you keep {net}. "))
    say += (f"उधार दिया {inr(t['credit_sales'])}, वापस आया {inr(t['repayments'])}।")
    say_en += (f"Credit given {inr(t['credit_sales'])}, repaid {inr(t['repayments'])}.")
    if t["sales_without_cost"]:
        say += f" {inr(t['sales_without_cost'])} की बिक्री का खरीद दाम पता नहीं, वह मुनाफ़े में नहीं जोड़ी।"
        say_en += (f" Profit leaves out {inr(t['sales_without_cost'])} of sales "
                   "with no known buying price.")
    return say, say_en
