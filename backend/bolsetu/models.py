"""Database tables. Every shop record carries a business_id."""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import (JSON, Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Integer, String, Text,
                        TypeDecorator, UniqueConstraint)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

IST = timezone(timedelta(hours=5, minutes=30))


def now():
    """UTC without tzinfo, so SQLite and PostgreSQL store the same thing."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Quantity(TypeDecorator):
    """Kept as whole thousandths, so 0.1 + 0.2 kg is exactly 0.3 kg."""
    impl = Integer
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else round(value * 1000)

    def process_result_value(self, value, dialect):
        return None if value is None else int(value) / 1000


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    preferred_language: Mapped[str] = mapped_column(String(10), default="en-IN")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Business(Base):
    __tablename__ = "businesses"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(80))
    # A tea stall makes what it sells. Its raw materials are costs, so its goods have no buying price.
    makes_goods: Mapped[bool] = mapped_column(Boolean, default=False)


class Product(Base):
    """Stock is not stored here. It is the sum of the product's inventory movements."""
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("business_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    name: Mapped[str] = mapped_column(String(40))
    name_hi: Mapped[str] = mapped_column(String(40))
    unit: Mapped[str] = mapped_column(String(10))
    sale_price: Mapped[int | None]
    reorder_level: Mapped[float | None] = mapped_column(Quantity)


class Customer(Base):
    """The balance is not stored here. It is worked out from the transactions."""
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("business_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    name: Mapped[str] = mapped_column(String(40))
    name_hi: Mapped[str] = mapped_column(String(40))


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint("business_id", "number"),
        CheckConstraint("type IN ('add_stock', 'sale', 'credit_sale', 'repayment', 'expense')"),
        CheckConstraint("status IN ('posted', 'undone')"),
        CheckConstraint("source IN ('entry', 'opening', 'sample')"),
        CheckConstraint("amount > 0"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    number: Mapped[int | None]  # Counts up within one shop. Only the shopkeeper's own entries have one.
    source: Mapped[str] = mapped_column(String(10), default="entry")
    type: Mapped[str] = mapped_column(String(20))
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"))
    amount: Mapped[int | None]  # Whole rupees. For add_stock, the total paid, if known.
    cost_category: Mapped[str | None] = mapped_column(String(20))  # Only for expense.
    cost_name: Mapped[str | None] = mapped_column(String(40))
    cost_name_hi: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(10), default="posted")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class TransactionItem(Base):
    __tablename__ = "transaction_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    quantity: Mapped[float] = mapped_column(Quantity)
    # What one unit had cost the shop when it was sold. Empty if the buying price was not known.
    unit_cost: Mapped[float | None] = mapped_column(Quantity)


class InventoryMovement(Base):
    """Every change to stock, plus or minus. Rows are only ever added."""
    __tablename__ = "inventory_movements"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"))
    change: Mapped[float] = mapped_column(Quantity)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Note(Base):
    """The shopkeeper's own comment on an entry."""
    __tablename__ = "notes"
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"), primary_key=True)
    text: Mapped[str] = mapped_column(String(200))


class CustomerAnswer(Base):
    """The customer's own yes or no to an entry, asked in the customer's language."""
    __tablename__ = "customer_answers"
    id: Mapped[int] = mapped_column(primary_key=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"), unique=True)
    language: Mapped[str] = mapped_column(String(10))
    asked: Mapped[str] = mapped_column(Text)  # The sentence the customer heard.
    answer: Mapped[str | None] = mapped_column(String(10))  # agreed, disputed, or empty while waiting
    heard: Mapped[str | None] = mapped_column(Text)  # The customer's words, or how they answered.
    answered_at: Mapped[datetime | None] = mapped_column(DateTime)


class ConversationSession(Base):
    """One browser. The cookie holds a random token and only its hash is stored."""
    __tablename__ = "conversation_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"))
    open_question: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class Message(Base):
    """What was said, by whom. Words only: recordings are never stored."""
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("conversation_sessions.id"), index=True)
    speaker: Mapped[str] = mapped_column(String(10))  # shopkeeper, bolsetu or customer
    text: Mapped[str] = mapped_column(Text)
    text_en: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class PendingAction(Base):
    """An entry read back to the shopkeeper that is waiting for a yes."""
    __tablename__ = "pending_actions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("conversation_sessions.id"), index=True)
    action: Mapped[dict] = mapped_column(JSON)
    heard: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="pending")
    result: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(20))
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"))
    heard: Mapped[str] = mapped_column(Text)  # The words the entry came from.
    before: Mapped[dict] = mapped_column(JSON)
    after: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Translation(Base):
    """A reply already translated, so the same sentence is not paid for again."""
    __tablename__ = "translations"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)  # Hash of language and text.
    text: Mapped[str] = mapped_column(Text)


class VisitorCredit(Base):
    """What one visitor has used in one day. Kept only when VISITOR_CREDIT_LIMIT is set."""
    __tablename__ = "visitor_credit"
    visitor: Mapped[str] = mapped_column(String(64), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    credits: Mapped[float] = mapped_column(Float, default=0)


class CreditUse(Base):
    """One Sarvam call and what it cost, in rupees of credits (estimated from list prices)."""
    __tablename__ = "credit_use"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    credits: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
