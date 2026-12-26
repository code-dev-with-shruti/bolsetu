"""The shop's rules. This is the only module that writes shop records.

The language model never reaches this code directly. The assistant builds an action from
checked ids and numbers, and post() runs it after the shopkeeper says yes.
"""
import difflib
import random
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import case, delete, func, select

from .models import (IST, AuditLog, Business, ConversationSession, Customer, CustomerAnswer,
                     InventoryMovement, Note, Message, PendingAction, Product, Transaction,
                     TransactionItem, User)

UNIT_HI = {"kg": "किलो", "litre": "लीटर", "packet": "पैकेट", "piece": "पीस"}
MAX_AMOUNT = 1_000_000

# What it costs to run the shop. "other" and "supplies" can carry a name the shopkeeper chooses.
COSTS = {
    "rent": ("दुकान का किराया", "Shop rent"),
    "stall": ("ठेले का खर्च", "Stall (thela) charges"),
    "staff": ("कर्मचारियों की तनख़्वाह", "Staff pay"),
    "electricity": ("बिजली", "Electricity"),
    "water": ("पानी", "Water"),
    "supplies": ("कच्चा माल और ज़रूरी सामान", "Raw materials and supplies"),
    "transport": ("आना-जाना और ढुलाई", "Transport"),
    "other": ("दूसरा खर्च", "Other"),
}
MAX_QUANTITY = 100_000

# name, Hindi name, unit, selling price, buying price, reorder level, opening stock
DEMO_PRODUCTS = [
    ("Rice", "चावल", "kg", 60, 48, 10, 40),
    ("Dal", "दाल", "kg", 140, 115, 5, 15),
    ("Sugar", "चीनी", "kg", 45, 38, 8, 25),
    ("Oil", "तेल", "litre", 150, 128, 5, 12),
    ("Tea", "चाय", "packet", 40, 32, 10, 6),
]
DEMO_CUSTOMERS = [("Ramesh", "रमेश", 1200), ("Sunita", "सुनीता", 450), ("Imran", "इमरान", None)]


class RecordError(Exception):
    """A request the records do not allow. Carries Hindi and English text."""

    def __init__(self, hi, en):
        super().__init__(en)
        self.hi, self.en = hi, en


# Shops

def create_demo_shop(db):
    user = User(name="Demo shopkeeper")
    db.add(user)
    db.flush()
    shop = Business(owner_user_id=user.id, name="Demo Kirana")
    db.add(shop)
    db.flush()
    seed(db, shop.id, user.id)
    return shop, user


def seed(db, shop_id, user_id):
    for name, name_hi, unit, price, cost, reorder, stock in DEMO_PRODUCTS:
        product = Product(business_id=shop_id, name=name, name_hi=name_hi, unit=unit,
                          sale_price=price, reorder_level=reorder)
        db.add(product)
        db.flush()
        _insert(db, shop_id, user_id, "add_stock", None, cost * stock, product.id, stock,
                source="opening")
    for name, name_hi, owed in DEMO_CUSTOMERS:
        customer = Customer(business_id=shop_id, name=name, name_hi=name_hi)
        db.add(customer)
        db.flush()
        if owed:
            _insert(db, shop_id, user_id, "credit_sale", customer.id, owed, None, None,
                    source="opening")


def reset(db, shop_id, user_id):
    lock(db, shop_id)
    ids = select(Transaction.id).where(Transaction.business_id == shop_id)
    sessions = select(ConversationSession.id).where(ConversationSession.business_id == shop_id)
    for table in (PendingAction, Message):
        db.execute(delete(table).where(table.session_id.in_(sessions)))
    for table in (TransactionItem, CustomerAnswer, Note):
        db.execute(delete(table).where(table.transaction_id.in_(ids)))
    for table in (AuditLog, InventoryMovement, Transaction, Customer, Product):
        db.execute(delete(table).where(table.business_id == shop_id))
    seed(db, shop_id, user_id)


def lock(db, shop_id):
    """Writes to one shop wait for each other, so two phones cannot sell the same last kilo."""
    db.execute(select(Business.id).where(Business.id == shop_id).with_for_update())


# Reading

def customers(db, shop_id, customer_id=None):
    owed = func.coalesce(func.sum(case(
        (Transaction.type == "credit_sale", Transaction.amount),
        (Transaction.type == "repayment", -Transaction.amount), else_=0)), 0)
    query = (select(Customer, owed)
             .outerjoin(Transaction, (Transaction.customer_id == Customer.id)
                        & (Transaction.status == "posted"))
             .where(Customer.business_id == shop_id).group_by(Customer.id).order_by(Customer.id))
    if customer_id is not None:
        query = query.where(Customer.id == customer_id)
    # The language each customer was last asked in, so the shopkeeper picks it only once.
    spoken = dict(db.execute(
        select(Transaction.customer_id, CustomerAnswer.language)
        .join(CustomerAnswer, CustomerAnswer.transaction_id == Transaction.id)
        .where(Transaction.business_id == shop_id).order_by(CustomerAnswer.id)).all())
    return [{"id": c.id, "name": c.name, "name_hi": c.name_hi, "balance": int(balance),
             "language": spoken.get(c.id)}
            for c, balance in db.execute(query)]


def products(db, shop_id, product_id=None):
    costs = _buying_prices(db, shop_id)
    query = (select(Product, func.sum(InventoryMovement.change))
             .outerjoin(InventoryMovement, InventoryMovement.product_id == Product.id)
             .where(Product.business_id == shop_id).group_by(Product.id).order_by(Product.id))
    if product_id is not None:
        query = query.where(Product.id == product_id)
    return [{"id": p.id, "name": p.name, "name_hi": p.name_hi, "unit": p.unit,
             "unit_hi": UNIT_HI[p.unit], "price": p.sale_price,
             "cost": costs.get(p.id), "stock": stock or 0,
             "reorder_level": p.reorder_level,
             "low": p.reorder_level is not None and (stock or 0) <= p.reorder_level}
            for p, stock in db.execute(query)]


def _buying_prices(db, shop_id):
    """Average price paid per unit, over every purchase whose price is known."""
    rows = db.execute(
        select(TransactionItem.product_id, func.sum(Transaction.amount),
               func.sum(TransactionItem.quantity))
        .join(Transaction, Transaction.id == TransactionItem.transaction_id)
        .where(Transaction.business_id == shop_id, Transaction.type == "add_stock",
               Transaction.status == "posted", Transaction.amount.is_not(None))
        .group_by(TransactionItem.product_id))
    return {product_id: round(int(paid) / quantity, 3) for product_id, paid, quantity in rows}


def customer(db, shop_id, id_):
    return next(iter(customers(db, shop_id, id_)), None)


def product(db, shop_id, id_):
    return next(iter(products(db, shop_id, id_)), None)


def find(rows, *names):
    """The row with one of these names, in either script."""
    wanted = {n.strip().casefold() for n in names if n and n.strip()}
    return next((r for r in rows if wanted & {r["name"].casefold(), r["name_hi"].casefold()}), None)


def find_similar(rows, *names):
    """The row whose name is close enough that speech recognition may have confused them."""
    best, score = None, 0.75
    for row in rows:
        for name in filter(None, names):
            for known in (row["name"], row["name_hi"]):
                ratio = difflib.SequenceMatcher(None, name.casefold(), known.casefold()).ratio()
                if ratio >= score:
                    best, score = row, ratio
    return best


def transactions(db, shop_id, limit=50, customer_id=None, type_=None, transaction_id=None,
                 posted_only=False):
    query = (select(Transaction, Customer.name, Product.name, Product.unit, TransactionItem.quantity,
                    CustomerAnswer.answer, Note.text)
             .outerjoin(Note, Note.transaction_id == Transaction.id)
             .outerjoin(CustomerAnswer, CustomerAnswer.transaction_id == Transaction.id)
             .outerjoin(Customer, Customer.id == Transaction.customer_id)
             .outerjoin(TransactionItem, TransactionItem.transaction_id == Transaction.id)
             .outerjoin(Product, Product.id == TransactionItem.product_id)
             .where(Transaction.business_id == shop_id, Transaction.number.is_not(None))
             .order_by(Transaction.number.desc()).limit(limit))
    if customer_id is not None:
        query = query.where(Transaction.customer_id == customer_id)
    if type_ is not None:
        query = query.where(Transaction.type == type_)
    if transaction_id is not None:
        query = query.where(Transaction.id == transaction_id)
    if posted_only:
        query = query.where(Transaction.status == "posted")
    return [{"id": t.id, "number": t.number, "type": t.type, "status": t.status, "amount": t.amount,
             "customer": customer_name, "product": product_name, "unit": unit, "quantity": quantity,
             "cost_category": t.cost_category, "cost": t.cost_category and cost_label(t)[1],
             "cost_hi": t.cost_category and cost_label(t)[0],
             "customer_answer": answer, "note": note, "created_at": local(t.created_at)}
            for t, customer_name, product_name, unit, quantity, answer, note in db.execute(query)]


def cost_label(t):
    """Hindi and English words for a cost, such as Shop rent, or Other: Repair."""
    hi, en = COSTS[t.cost_category]
    if not t.cost_name:
        return hi, en
    return f"{hi}: {t.cost_name_hi or t.cost_name}", f"{en}: {t.cost_name}"


def daily_report(db, shop_id, day=None):
    """Totals for one Indian calendar day. Undone entries do not count."""
    day = day or datetime.now(IST).date()
    start = datetime.combine(day, time(), IST).astimezone(timezone.utc).replace(tzinfo=None)
    totals = dict(db.execute(
        select(Transaction.type, func.sum(Transaction.amount))
        .where(Transaction.business_id == shop_id, Transaction.source != "opening",
               Transaction.status == "posted", Transaction.created_at >= start,
               Transaction.created_at < start + timedelta(days=1))
        .group_by(Transaction.type)).all())
    return {"date": day.isoformat(), "cash_sales": int(totals.get("sale") or 0),
            "credit_sales": int(totals.get("credit_sale") or 0),
            "repayments": int(totals.get("repayment") or 0)}


def low_stock(db, shop_id):
    return [p for p in products(db, shop_id) if p["low"]]


def audit(db, shop_id, limit=50):
    rows = db.scalars(select(AuditLog).where(AuditLog.business_id == shop_id)
                      .order_by(AuditLog.id.desc()).limit(limit))
    return [{"action": a.action, "transaction_id": a.transaction_id, "heard": a.heard,
             "before": a.before, "after": a.after, "created_at": local(a.created_at)} for a in rows]


# Writing

def check(db, shop_id, action):
    """Business rules. Run when an entry is read back, and again when it is saved."""
    if action["type"] == "undo":
        return _check_undo(db, shop_id, action["transaction_id"])
    if (action.get("amount") or 0) > MAX_AMOUNT or (action.get("quantity") or 0) > MAX_QUANTITY:
        raise RecordError("यह संख्या बहुत बड़ी है, फिर से बोलिए।",
                          "That number looks too large. Please say it again.")
    if action["type"] in ("sale", "credit_sale") and action.get("product_id"):
        p = product(db, shop_id, action["product_id"])
        if action["quantity"] > p["stock"]:
            raise RecordError(f"स्टॉक में सिर्फ़ {num(p['stock'])} {p['unit_hi']} {p['name_hi']} है।",
                              f"Only {num(p['stock'])} {p['unit']} of {p['name']} is in stock.")
    if action["type"] == "repayment":
        c = customer(db, shop_id, action["customer_id"])
        if action["amount"] > c["balance"]:
            raise RecordError(f"{c['name_hi']} का उधार सिर्फ़ {inr(c['balance'])} है।",
                              f"{c['name']} only owes {inr(c['balance'])}.")


def _check_undo(db, shop_id, transaction_id):
    t = _posted(db, shop_id, transaction_id)
    if t.type == "credit_sale":
        c = customer(db, shop_id, t.customer_id)
        if c["balance"] < t.amount:
            raise RecordError(f"{c['name_hi']} इसका पैसा चुका चुके हैं, इसलिए यह एंट्री नहीं हट सकती।",
                              f"{c['name']} has already repaid some of this, so it cannot be undone.")
    if t.type == "add_stock":
        item = db.scalar(select(TransactionItem).where(TransactionItem.transaction_id == t.id))
        p = product(db, shop_id, item.product_id)
        if p["stock"] < item.quantity:
            raise RecordError(f"इसमें से कुछ {p['name_hi']} बिक चुका है, इसलिए यह एंट्री नहीं हट सकती।",
                              f"Some of this {p['name']} is already sold, so it cannot be undone.")


def _posted(db, shop_id, transaction_id):
    t = db.scalar(select(Transaction).where(
        Transaction.id == transaction_id, Transaction.business_id == shop_id,
        Transaction.number.is_not(None), Transaction.status == "posted"))
    if not t:
        raise RecordError("यह एंट्री नहीं मिली या पहले ही हट चुकी है।",
                          "That entry was not found, or it is already undone.")
    return t


def post(db, shop_id, user_id, action, heard):
    """Save one confirmed action. Returns the transaction it wrote or undid."""
    lock(db, shop_id)
    check(db, shop_id, action)
    if action["type"] == "undo":
        return _undo(db, shop_id, user_id, action["transaction_id"], heard)

    # New customers and products are created only here, after the shopkeeper has said yes.
    customer_id, product_id = action.get("customer_id"), action.get("product_id")
    if action.get("new_customer"):
        customer_id = _create(db, shop_id, Customer, customers(db, shop_id), action["new_customer"])
    if action.get("new_product"):
        product_id = _create(db, shop_id, Product, products(db, shop_id), action["new_product"])

    before = _snapshot(db, shop_id, customer_id, product_id)
    t = _insert(db, shop_id, user_id, action["type"], customer_id, action.get("amount"),
                product_id, action.get("quantity"),
                **{k: action[k] for k in ("cost_category", "cost_name", "cost_name_hi") if k in action})
    if action.get("day"):  # Noon, so the date is the same in any nearby time zone.
        noon = datetime.combine(date.fromisoformat(action["day"]), time(12), IST)
        t.created_at = noon.astimezone(timezone.utc).replace(tzinfo=None)
        db.flush()
    _log(db, t, user_id, action["type"], heard, before,
         _snapshot(db, shop_id, customer_id, product_id))
    return t


def correct(db, shop_id, user_id, transaction_id, amount, quantity):
    """Change a saved entry: undo it and write it again, so the audit log keeps both."""
    lock(db, shop_id)
    old = _posted(db, shop_id, transaction_id)
    item = db.scalar(select(TransactionItem).where(TransactionItem.transaction_id == old.id))
    action = {"type": old.type, "customer_id": old.customer_id, "amount": amount or old.amount,
              "product_id": item and item.product_id, "quantity": item and (quantity or item.quantity),
              "cost_category": old.cost_category, "cost_name": old.cost_name, "cost_name_hi": old.cost_name_hi}
    if action["amount"] == old.amount and action["quantity"] == (item and item.quantity):
        return old
    words = f"Corrected entry {old.number}"
    post(db, shop_id, user_id, {"type": "undo", "transaction_id": old.id}, words)
    new = post(db, shop_id, user_id, action, words)
    new.created_at = old.created_at
    db.flush()
    return new


def set_note(db, transaction_id, text):
    note = db.get(Note, transaction_id)
    if note:
        note.text = text
    elif text:
        db.add(Note(transaction_id=transaction_id, text=text))
    db.flush()


def _create(db, shop_id, table, existing, fields):
    row = find(existing, fields["name"], fields["name_hi"])
    if row:  # Another phone added it while this entry was waiting.
        return row["id"]
    row = table(business_id=shop_id, **fields)
    db.add(row)
    db.flush()
    return row.id


def _insert(db, shop_id, user_id, type_, customer_id, amount, product_id, quantity,
            source="entry", **cost):
    number = None
    if source == "entry":
        number = 1 + (db.scalar(select(func.max(Transaction.number))
                                .where(Transaction.business_id == shop_id)) or 0)
    unit_cost = None
    if product_id and type_ != "add_stock":
        unit_cost = _buying_prices(db, shop_id).get(product_id)
    t = Transaction(business_id=shop_id, number=number, source=source, type=type_,
                    customer_id=customer_id, amount=amount, created_by=user_id, **cost)
    db.add(t)
    db.flush()
    if product_id:
        change = quantity if type_ == "add_stock" else -quantity
        db.add_all([
            TransactionItem(transaction_id=t.id, product_id=product_id, quantity=quantity,
                            unit_cost=unit_cost),
            InventoryMovement(business_id=shop_id, product_id=product_id, transaction_id=t.id,
                              change=change)])
        db.flush()
    return t


def _undo(db, shop_id, user_id, transaction_id, heard):
    t = _posted(db, shop_id, transaction_id)
    item = db.scalar(select(TransactionItem).where(TransactionItem.transaction_id == t.id))
    product_id = item.product_id if item else None
    before = _snapshot(db, shop_id, t.customer_id, product_id)
    t.status = "undone"
    if item:
        change = -item.quantity if t.type == "add_stock" else item.quantity
        db.add(InventoryMovement(business_id=shop_id, product_id=product_id, transaction_id=t.id,
                                 change=change))
    db.flush()
    _log(db, t, user_id, "undo", heard, before, _snapshot(db, shop_id, t.customer_id, product_id))
    return t


def _snapshot(db, shop_id, customer_id, product_id):
    state = {}
    if customer_id:
        c = customer(db, shop_id, customer_id)
        state["customer"] = {k: c[k] for k in ("id", "name", "balance")}
    if product_id:
        p = product(db, shop_id, product_id)
        state["product"] = {k: p[k] for k in ("id", "name", "stock", "unit")}
    return state


def _log(db, t, user_id, action, heard, before, after):
    db.add(AuditLog(business_id=t.business_id, actor_id=user_id, action=action,
                    transaction_id=t.id, heard=heard, before=before,
                    after={**after, "amount": t.amount, "status": t.status}))


def add_sample_year(db, shop_id, user_id):
    """Fill the reports with a made-up year, so they can be shown before a shop has history.

    Goods bought equal goods sold and all credit is repaid, so today's stock and balances
    do not change. Reset removes it.
    """
    lock(db, shop_id)
    if has_sample(db, shop_id):
        return
    goods = [p for p in products(db, shop_id) if p["price"] and p["cost"]]
    people = customers(db, shop_id)
    if not goods or not people:
        return
    rng = random.Random(7)
    today = datetime.now(IST).date()
    first = today - timedelta(days=364)
    rows = []  # (Transaction, product or None, quantity)

    def add(day, type_, amount, product=None, quantity=None, person=None, hour=None, cost=None):
        moment = datetime.combine(day, time(hour or rng.randint(9, 20), rng.randint(0, 59)), IST)
        rows.append((Transaction(
            business_id=shop_id, source="sample", type=type_, amount=amount, created_by=user_id,
            customer_id=person and person["id"], cost_category=cost,
            created_at=moment.astimezone(timezone.utc).replace(tzinfo=None)), product, quantity))

    for day in (first + timedelta(days=n) for n in range(364)):
        for due, cost, amount in ((1, "rent", 4000), (5, "staff", 3000), (10, "supplies", 300),
                                  (12, "electricity", rng.randint(500, 900)), (12, "water", 150)):
            if day.day == due:
                add(day, "expense", amount, cost=cost, hour=11)

    for week in range(0, 364, 7):
        sold = {}
        for day in (first + timedelta(days=week + n) for n in range(7)):
            busy = 1.5 if day.month in (10, 11) else 1.2 if day.weekday() >= 5 else 1
            for _ in range(rng.randint(3, 5)):
                p = rng.choice(goods)
                quantity = max(1, round(rng.randint(2, 8) * busy))
                sold[p["id"]] = sold.get(p["id"], 0) + quantity
                if rng.random() < 0.25:
                    person = rng.choice(people)
                    add(day, "credit_sale", quantity * p["price"], p, quantity, person)
                    left = (today - day).days - 1
                    repaid = day + timedelta(days=rng.randint(min(3, left), min(25, left)))
                    add(repaid, "repayment", quantity * p["price"], person=person, hour=21)
                else:
                    add(day, "sale", quantity * p["price"], p, quantity)
        for p in goods:
            if p["id"] in sold:
                quantity = sold[p["id"]]
                add(first + timedelta(days=week), "add_stock", round(quantity * p["cost"]), p,
                    quantity, hour=8)
    db.add_all(t for t, _, _ in rows)
    db.flush()
    for t, p, quantity in rows:
        if p:
            bought = t.type == "add_stock"
            db.add_all([
                TransactionItem(transaction_id=t.id, product_id=p["id"], quantity=quantity,
                                unit_cost=None if bought else p["cost"]),
                InventoryMovement(business_id=shop_id, product_id=p["id"], transaction_id=t.id,
                                  change=quantity if bought else -quantity, created_at=t.created_at)])


def has_sample(db, shop_id):
    return db.scalar(select(Transaction.id).where(
        Transaction.business_id == shop_id, Transaction.source == "sample").limit(1)) is not None


# Formatting

def local(moment):
    return moment.replace(tzinfo=timezone.utc).astimezone(IST).isoformat(timespec="seconds")


def num(value):
    return f"{value:.3f}".rstrip("0").rstrip(".")


def inr(amount):
    """1234567 -> ₹12,34,567"""
    if amount < 0:
        return "-" + inr(-amount)
    s = str(int(amount))
    head, tail = s[:-3], s[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return "₹" + ",".join(groups + [tail])
