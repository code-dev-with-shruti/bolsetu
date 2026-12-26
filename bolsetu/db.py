"""Database connection. SQLite on a laptop, PostgreSQL when DATABASE_URL points to one."""
from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from . import config
from .models import Base

engine = create_engine(config.DATABASE_URL, pool_pre_ping=True)

if engine.dialect.name == "sqlite":
    @event.listens_for(engine, "connect")
    def _connect(connection, _):
        connection.isolation_level = None  # SQLAlchemy sends BEGIN itself, below.
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")

    @event.listens_for(engine, "begin")
    def _begin(connection):
        connection.exec_driver_sql("BEGIN IMMEDIATE")


def init():
    Base.metadata.create_all(engine)


@contextmanager
def session():
    """One database transaction: everything inside is saved together, or nothing is."""
    with Session(engine, expire_on_commit=False) as db, db.begin():
        yield db
