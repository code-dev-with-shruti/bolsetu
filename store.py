"""The shop's records. This is the only code that writes to the database."""
import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).with_name("bolsetu.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (id INTEGER PRIMARY KEY, name TEXT, name_hi TEXT);
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY, name TEXT, name_hi TEXT, unit TEXT, unit_hi TEXT, price INTEGER);
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY, type TEXT NOT NULL, customer_id INTEGER REFERENCES customers(id),
    product_id INTEGER REFERENCES products(id), quantity REAL, amount INTEGER,
    opening INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')));
CREATE TABLE IF NOT EXISTS pending_actions (
    id TEXT PRIMARY KEY, payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending');
"""

CUSTOMERS = [(1, "Ramesh", "रमेश"), (2, "Sunita", "सुनीता"), (3, "Imran", "इमरान")]
PRODUCTS = [
    (1, "Rice", "चावल", "kg", "किलो", 60),
    (2, "Dal", "दाल", "kg", "किलो", 140),
    (3, "Sugar", "चीनी", "kg", "किलो", 45),
    (4, "Oil", "तेल", "litre", "लीटर", 150),
]
OPENING = [
    ("credit_sale", 1, None, None, 1200), ("credit_sale", 2, None, None, 450),
    ("add_stock", None, 1, 40, None), ("add_stock", None, 2, 15, None),
    ("add_stock", None, 3, 25, None), ("add_stock", None, 4, 12, None),
]


class RecordError(Exception):
    """A request the records do not allow. Carries Hindi and English text."""

    def __init__(self, hi, en):
        super().__init__(en)
        self.hi, self.en = hi, en


@contextmanager
def connect():
    db = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    finally:
        db.close()


def init():
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    db.close()
    with connect() as db:
        if not db.execute("SELECT 1 FROM customers").fetchone():
            _seed(db)


def reset():
    with connect() as db:
        for table in ("pending_actions", "transactions", "customers", "products"):
            db.execute(f"DELETE FROM {table}")
        _seed(db)


def _seed(db):
    db.executemany("INSERT INTO customers VALUES (?,?,?)", CUSTOMERS)
    db.executemany("INSERT INTO products VALUES (?,?,?,?,?,?)", PRODUCTS)
    db.executemany(
        "INSERT INTO transactions (type, customer_id, product_id, quantity, amount, opening) "
        "VALUES (?,?,?,?,?,1)", OPENING)


# Balances and stock are always worked out from the transactions.
CUSTOMER_SQL = """
SELECT c.*, COALESCE(SUM(CASE t.type WHEN 'credit_sale' THEN t.amount
                                     WHEN 'repayment' THEN -t.amount END), 0) AS balance
FROM customers c LEFT JOIN transactions t ON t.customer_id = c.id {where} GROUP BY c.id"""
PRODUCT_SQL = """
SELECT p.*, COALESCE(SUM(CASE t.type WHEN 'add_stock' THEN t.quantity
                                     WHEN 'sale' THEN -t.quantity END), 0) AS stock
FROM products p LEFT JOIN transactions t ON t.product_id = p.id {where} GROUP BY p.id"""


def customers(db):
    return [dict(r) for r in db.execute(CUSTOMER_SQL.format(where=""))]


def products(db):
    return [dict(r) for r in db.execute(PRODUCT_SQL.format(where=""))]


def customer(db, id_):
    row = db.execute(CUSTOMER_SQL.format(where="WHERE c.id = ?"), (id_,)).fetchone()
    return dict(row) if row else None


def product(db, id_):
    row = db.execute(PRODUCT_SQL.format(where="WHERE p.id = ?"), (id_,)).fetchone()
    return dict(row) if row else None


def find_product(db, *names):
    """The product with one of these names, in either script."""
    wanted = {n.strip().casefold() for n in names if n and n.strip()}
    for p in products(db):
        if wanted & {p["name"].casefold(), p["name_hi"].casefold()}:
            return p
    return None


def today(db):
    row = db.execute("""
        SELECT COALESCE(SUM(CASE WHEN type = 'sale' THEN amount END), 0) AS cash_sales,
               COALESCE(SUM(CASE WHEN type = 'credit_sale' THEN amount END), 0) AS credit_sales
        FROM transactions WHERE opening = 0 AND date(created_at) = date('now', 'localtime')""")
    return dict(row.fetchone())


def recent(db, limit=6):
    return [dict(r) for r in db.execute("""
        SELECT t.id, t.type, t.quantity, t.amount, t.created_at,
               c.name AS customer, p.name AS product, p.unit
        FROM transactions t LEFT JOIN customers c ON c.id = t.customer_id
        LEFT JOIN products p ON p.id = t.product_id
        WHERE t.opening = 0 ORDER BY t.id DESC LIMIT ?""", (limit,))]


def check(db, action):
    """Business rules. Run when an action is proposed and again when it is saved."""
    if action["type"] == "sale":
        p = product(db, action["product_id"])
        if action["quantity"] > p["stock"]:
            raise RecordError(
                f"स्टॉक में सिर्फ़ {num(p['stock'])} {p['unit_hi']} {p['name_hi']} है।",
                f"Only {num(p['stock'])} {p['unit']} of {p['name']} is in stock.")
    if action["type"] == "repayment":
        c = customer(db, action["customer_id"])
        if action["amount"] > c["balance"]:
            raise RecordError(
                f"{c['name_hi']} का उधार सिर्फ़ {inr(c['balance'])} है।",
                f"{c['name']} only owes {inr(c['balance'])}.")


def propose(db, action):
    check(db, action)
    db.execute("UPDATE pending_actions SET status = 'replaced' WHERE status = 'pending'")
    id_ = uuid.uuid4().hex
    db.execute("INSERT INTO pending_actions (id, payload) VALUES (?, ?)", (id_, json.dumps(action)))
    return id_


def commit(db, id_):
    """Save a confirmed action once. A second confirm finds nothing pending."""
    row = db.execute("SELECT payload FROM pending_actions WHERE id = ? AND status = 'pending'",
                     (id_,)).fetchone()
    if not row:
        raise RecordError("यह एंट्री पहले ही पूरी हो चुकी है।", "This entry is no longer waiting.")
    action = json.loads(row["payload"])
    check(db, action)
    db.execute("UPDATE pending_actions SET status = 'confirmed' WHERE id = ?", (id_,))
    new = action.pop("new_product", None)
    if new:
        # Products are created only here, after the shopkeeper has said yes.
        action["product_id"] = db.execute(
            "INSERT INTO products (name, name_hi, unit, unit_hi, price) "
            "VALUES (:name, :name_hi, :unit, :unit_hi, NULL)", new).lastrowid
    cur = db.execute(
        "INSERT INTO transactions (type, customer_id, product_id, quantity, amount) "
        "VALUES (:type, :customer_id, :product_id, :quantity, :amount)", action)
    return action, cur.lastrowid


def cancel(db, id_):
    db.execute("UPDATE pending_actions SET status = 'cancelled' "
               "WHERE id = ? AND status = 'pending'", (id_,))


def num(value):
    return f"{value:g}"


def inr(amount):
    """1234567 -> ₹12,34,567"""
    s = str(int(amount))
    head, tail = s[:-3], s[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return "₹" + ",".join(groups + [tail])
