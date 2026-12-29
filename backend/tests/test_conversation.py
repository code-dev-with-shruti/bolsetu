"""The conversation is kept in the database."""
import os
import subprocess
import sys

import httpx

from bolsetu import config, sarvam


def test_a_new_shop_opens_in_english_and_keeps_the_chosen_language(phone):
    assert phone.get("/api/state").json()["language"] == "en-IN"
    assert phone.say("Ramesh ne 500 ka udhaar liya")["say_language"] == "en-IN"
    phone.post("/api/language", json={"language": "hi-IN"})
    phone.post("/api/session")
    assert phone.get("/api/state").json()["language"] == "hi-IN"


def test_everything_said_is_kept(phone):
    phone.post("/api/language", json={"language": "hi-IN"})
    reply = phone.say("Ramesh ne 500 ka udhaar liya")
    kept = phone.get("/api/conversation").json()
    assert [m["text"] for m in kept["messages"]] == ["Ramesh ne 500 ka udhaar liya", reply["say"]]
    assert kept["pending_id"] == reply["id"]
    phone.confirm(reply)
    kept = phone.get("/api/conversation").json()
    assert kept["pending_id"] is None
    assert [m["speaker"] for m in kept["messages"]] == ["shopkeeper", "bolsetu"] * 2
    assert kept["messages"][2]["text"] == "हाँ" and kept["messages"][3]["status"] == "saved"


def test_words_are_kept_when_sarvam_fails(phone, monkeypatch):
    def fail(*_):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(config, "MODE", "live")
    monkeypatch.setattr(config, "SARVAM_API_KEY", "test")
    monkeypatch.setattr(sarvam, "understand", fail)
    assert phone.post("/api/assistant/message", json={"text": "Ramesh"}).status_code == 502
    assert [m["text"] for m in phone.get("/api/conversation").json()["messages"]] == ["Ramesh"]


def test_shops_do_not_see_each_other(new_phone):
    mine, other = new_phone(), new_phone()
    mine.say("Ramesh ne 500 ka udhaar liya")
    assert other.get("/api/conversation").json()["messages"] == []
    mine.post("/api/reset")
    assert mine.get("/api/conversation").json()["messages"] == []


def test_a_question_survives_a_restart(phone):
    """A second copy of the app, started fresh, continues the same conversation."""
    phone.say("Ramesh ne 500 diye")
    code = ("import sys; from fastapi.testclient import TestClient; from bolsetu.api import app; "
            "c = TestClient(app, cookies={'bolsetu_session': sys.argv[1]}); "
            "print(len(c.get('/api/conversation').json()['messages'])); "
            "print(c.post('/api/assistant/message', json={'text': 'udhaar chukaya'}).json()['say_en'])")
    done = subprocess.run([sys.executable, "-W", "ignore", "-c", code, phone.cookies["bolsetu_session"]],
                          capture_output=True, text=True, cwd=config.BACKEND, env=os.environ)
    assert done.stdout.splitlines() == ["2", "Record ₹500 repaid by Ramesh?"], done.stderr
