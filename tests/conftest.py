"""Tests never contact Sarvam. They run on a temporary SQLite file, or on TEST_DATABASE_URL."""
import os
import tempfile
from pathlib import Path

folder = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{folder}/test.db"
os.environ["BOLSETU_DATA"] = folder
os.environ["BOLSETU_MODE"] = "practice"
os.environ["SARVAM_API_KEY"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from bolsetu import config, sarvam  # noqa: E402
from bolsetu.api import app  # noqa: E402
from bolsetu.db import engine  # noqa: E402
from bolsetu.models import Base  # noqa: E402


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(config, "SPEECH_CACHE", tmp_path / "speech")

    def no_network():
        raise AssertionError("A test tried to call Sarvam.")
    monkeypatch.setattr(sarvam, "client", no_network)


class Phone(TestClient):
    """A browser with its own demo shop."""

    def __init__(self):
        super().__init__(app)
        self.post("/api/session").raise_for_status()

    def say(self, text):
        return self.post("/api/assistant/message", json={"text": text}).json()

    def confirm(self, reply):
        return self.post("/api/actions/confirm", json={"id": reply["id"]}).json()

    def owed(self, name):
        return next(c["balance"] for c in self.get("/api/customers").json() if c["name"] == name)

    def stock(self, name):
        return next(p["stock"] for p in self.get("/api/products").json() if p["name"] == name)


@pytest.fixture
def new_phone():
    return Phone


@pytest.fixture
def phone(clean):
    return Phone()
