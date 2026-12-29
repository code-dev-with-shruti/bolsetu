"""Sarvam credits: when they are spent, when they are not, and what happens if Sarvam fails."""
import json

import httpx
import pytest
from sarvamai.core.api_error import ApiError

from bolsetu import config, sarvam
from bolsetu.intents import Request


@pytest.fixture
def live(monkeypatch):
    """Live mode with stand-ins for Sarvam. Returns the calls that were made."""
    calls = []
    model_reply = {"intent": "check_balance"}

    def fake(name, result, cost):
        def call(*args):
            calls.append((name, args))
            return (json.dumps(model_reply) if name == "understand" else result), cost
        monkeypatch.setattr(sarvam, name, call)

    monkeypatch.setattr(config, "MODE", "live")
    monkeypatch.setattr(config, "SARVAM_API_KEY", "test")
    fake("transcribe", "kitna udhaar hai", 0.04)
    fake("understand", None, 0.01)
    fake("speak", b"RIFF", 0.1)
    calls_and_reply = type("Live", (), {"calls": calls, "reply": model_reply})
    return calls_and_reply


def names(live):
    return [name for name, _ in live.calls]


def record(phone, seconds="3"):
    return phone.post("/api/assistant/voice", data={"seconds": seconds},
                      files={"audio": ("speech.webm", b"sound", "audio/webm")})


def test_practice_mode_never_calls_sarvam(phone):
    assert record(phone).status_code == 503
    assert phone.post("/api/speak", json={"text": "नमस्ते"}).status_code == 503
    assert phone.say("kitna udhaar hai")["status"] == "answer"
    assert phone.get("/api/credits").json()["spent_today"] == 0


def test_spending_is_recorded(phone, live):
    assert record(phone).json()["say_en"] == "All customers together owe ₹1,650."
    used = phone.get("/api/credits").json()
    assert used["spent_today"] == 0.05
    assert set(used["calls"]) == {"speech_to_text", "understanding"}


def test_same_sentence_is_only_paid_for_once(phone, live):
    for _ in range(3):
        assert phone.post("/api/speak", json={"text": "नमस्ते"}).content == b"RIFF"
    assert names(live) == ["speak"]


def test_yes_costs_no_model_call(phone, live):
    ramesh = next(c["id"] for c in phone.get("/api/customers").json() if c["name"] == "Ramesh")
    live.reply.update(intent="credit_sale", customer_id=ramesh, amount=500)
    phone.say("Ramesh ne 500 ka udhaar liya")
    assert phone.say("haan")["status"] == "saved"
    assert names(live) == ["understand"]


def test_daily_limit_stops_calls_but_not_saving(phone, live, monkeypatch):
    ramesh = next(c["id"] for c in phone.get("/api/customers").json() if c["name"] == "Ramesh")
    live.reply.update(intent="credit_sale", customer_id=ramesh, amount=500)
    reply = phone.say("Ramesh ne 500 ka udhaar liya")
    monkeypatch.setattr(config, "DAILY_CREDIT_LIMIT", 0.01)
    assert record(phone).status_code == 503
    assert names(live) == ["understand"]
    assert phone.confirm(reply)["status"] == "saved"


@pytest.mark.parametrize("bad", [
    {"intent": "delete_everything"}, {"intent": "sale", "quantity": -5}, {"intent": "repayment", "amount": 0},
])
def test_bad_model_reply_saves_nothing(phone, live, bad):
    live.reply.clear()
    live.reply.update(bad)
    assert phone.say("kuch bhi")["status"] == "question"
    assert phone.get("/api/transactions").json() == []


def test_one_visitor_cannot_use_up_the_credits(new_phone, live, monkeypatch):
    monkeypatch.setattr(config, "VISITOR_CREDIT_LIMIT", 0.1)
    first, second = new_phone(), new_phone()
    assert [record(first).status_code for _ in range(3)] == [200, 200, 503]
    assert "free turns" in record(first).json()["detail"]
    assert record(second).status_code == 200
    assert first.get("/api/customers").status_code == 200


def test_a_laptop_has_no_visitor_limit(phone, live):
    assert [record(phone).status_code for _ in range(5)] == [200] * 5


def test_model_cannot_use_an_unknown_customer(phone, live):
    live.reply.update(intent="credit_sale", customer_id=99999, amount=500)
    assert phone.say("Ramesh ne 500 ka udhaar liya")["status"] == "question"


@pytest.mark.parametrize("error", [
    ApiError(status_code=402, body={"error": {"message": "No credits"}}), httpx.ConnectError("down"),
])
def test_words_are_kept_when_understanding_fails(phone, live, monkeypatch, error):
    def fail(*_):
        raise error
    monkeypatch.setattr(sarvam, "understand", fail)
    response = record(phone)
    assert response.status_code == 502
    assert response.json()["heard"] == "kitna udhaar hai"


def test_long_recording_is_refused_before_spending(phone, live):
    response = phone.post("/api/assistant/voice", files={"audio": ("a.webm", b"0" * 2_000_001, "audio/webm")})
    assert response.status_code == 413
    assert record(phone, seconds="31").status_code == 422
    assert live.calls == []


def test_schema_sent_to_the_model_matches_what_is_accepted():
    from bolsetu.intents import RESPONSE_SCHEMA
    assert RESPONSE_SCHEMA["required"] == list(Request.model_fields)


def test_replies_in_the_chosen_language(phone, live, monkeypatch):
    asked = []

    def translate(text, language):
        asked.append(text)
        return "மொத்த கடன் ₹1,650.", 0.1
    monkeypatch.setattr(sarvam, "translate", translate)
    phone.post("/api/language", json={"language": "ta-IN"}).raise_for_status()
    for _ in range(2):
        reply = phone.say("kitna udhaar hai")
        assert (reply["say"], reply["say_language"]) == ("மொத்த கடன் ₹1,650.", "ta-IN")
    assert len(asked) == 1  # The second time is free.


@pytest.mark.parametrize("bad", ["மொத்த கடன் ₹16,50.0", "மொத்த கடன்", "₹1,650 ₹2"])
def test_translation_that_changes_a_number_is_not_used(phone, live, monkeypatch, bad):
    monkeypatch.setattr(sarvam, "translate", lambda *_: (bad, 0.1))
    phone.post("/api/language", json={"language": "ta-IN"})
    reply = phone.say("kitna udhaar hai")
    assert (reply["say"], reply["say_language"]) == (reply["say_en"], "en-IN")


def test_saving_works_when_translation_fails(phone, live, monkeypatch):
    def fail(*_):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(sarvam, "translate", fail)
    phone.post("/api/language", json={"language": "te-IN"})
    ramesh = next(c["id"] for c in phone.get("/api/customers").json() if c["name"] == "Ramesh")
    live.reply.update(intent="credit_sale", customer_id=ramesh, amount=500)
    phone.say("Ramesh ne 500 ka udhaar liya")
    assert phone.say("అవును")["status"] == "saved"
    assert phone.owed("Ramesh") == 1700


def test_unknown_language_is_refused(phone):
    assert phone.post("/api/language", json={"language": "fr-FR"}).status_code == 422


def test_a_reply_cut_short_is_asked_for_again(phone, live, monkeypatch):
    ramesh = next(c["id"] for c in phone.get("/api/customers").json() if c["name"] == "Ramesh")
    whole = json.dumps({"intent": "credit_sale", "customer_id": ramesh, "amount": 500})
    replies = iter(["", whole])
    monkeypatch.setattr(sarvam, "understand", lambda *_: (next(replies), 0.01))
    assert phone.say("Ramesh ne 500 ka udhaar liya")["status"] == "confirm"
    assert next(replies, None) is None
