"""The real Sarvam SDK, with its network replaced, so request and cost code is covered too."""
import base64
import json

import httpx
import pytest
from sarvamai import SarvamAI

from bolsetu import sarvam

CUSTOMERS = [{"id": 7, "name": "Ramesh", "name_hi": "रमेश", "balance": 1200}]
PRODUCTS = [{"id": 9, "name": "Rice", "name_hi": "चावल", "unit": "kg"}]


@pytest.fixture
def requests(monkeypatch):
    seen = {}

    def answer(request):
        path = request.url.path
        seen[path] = request.read()
        if "speech-to-text" in path:
            return httpx.Response(200, json={"request_id": "1", "transcript": " रमेश ने 500 दिए "})
        if "text-to-speech" in path:
            return httpx.Response(200, json={"request_id": "1", "audios": [base64.b64encode(b"RIFF").decode()]})
        if "translate" in path:
            return httpx.Response(200, json={"translated_text": "₹500 சேமிக்கவா?", "source_language_code": "en-IN"})
        return httpx.Response(200, json={
            "id": "1", "object": "chat.completion", "created": 1, "model": sarvam.LLM_MODEL,
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": 'Here: {"intent": "unsupported"}'}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}})

    client = SarvamAI(api_subscription_key="test",
                      httpx_client=httpx.Client(transport=httpx.MockTransport(answer)))
    monkeypatch.setattr(sarvam, "client", lambda: client)
    return seen


def test_transcribe(requests):
    text, cost = sarvam.transcribe(b"sound", "a.webm", "audio/webm", 5, ["रमेश"])
    assert text == "रमेश ने 500 दिए"
    assert cost == pytest.approx(0.0408, abs=0.001)
    assert sarvam.STT_MODEL.encode() in next(iter(requests.values()))


def test_understand(requests):
    raw, cost = sarvam.understand("haan", {"text": "Rakes ne 500 liya", "asked": "Is this Ramesh?"},
                                  CUSTOMERS, PRODUCTS)
    assert json.loads(raw) == {"intent": "unsupported"}
    assert cost == pytest.approx(0.0125)
    system, user = json.loads(next(iter(requests.values())))["messages"]
    assert '"id": 7' in system["content"] and "1200" not in system["content"]
    assert "Question asked: Is this Ramesh?" in user["content"]


def test_speak(requests):
    assert sarvam.speak("नमस्ते", "hi-IN") == (b"RIFF", pytest.approx(0.012))


def test_translate(requests):
    assert sarvam.translate("Save ₹500?", "ta-IN") == ("₹500 சேமிக்கவா?", pytest.approx(0.02))
    sent = json.loads(next(iter(requests.values())))
    assert sent["target_language_code"] == "ta-IN" and sent["numerals_format"] == "international"
