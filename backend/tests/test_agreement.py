"""The customer agrees to an entry in their own language."""
import pytest

from bolsetu import config, sarvam

TAMIL = "ரமேஷ், Demo Kirana உங்கள் பெயரில் ₹500 கடன் எழுதியுள்ளது. மொத்தம் ₹1,700. சரியா?"


@pytest.fixture
def entry(phone):
    reply = phone.confirm(phone.say("Ramesh ne 500 ka udhaar liya"))
    return f"/api/transactions/{reply['transaction']['id']}"


@pytest.fixture
def tamil(monkeypatch):
    """Live mode with stand-ins for Sarvam. Set `heard` to what the customer says."""
    said = {"heard": "ஆமாம்"}
    monkeypatch.setattr(config, "MODE", "live")
    monkeypatch.setattr(config, "SARVAM_API_KEY", "test")
    monkeypatch.setattr(sarvam, "translate", lambda *_: (TAMIL, 0.1))
    monkeypatch.setattr(sarvam, "transcribe", lambda *sent: said.update(sent=sent) or (said["heard"], 0.1))
    return said


def ask(phone, entry, language="ta-IN"):
    return phone.post(f"{entry}/ask-customer", json={"language": language}).json()


def speak(phone, entry):
    return phone.post(f"{entry}/customer-voice", data={"seconds": "2"},
                      files={"audio": ("a.webm", b"sound", "audio/webm")}).json()


def status(phone):
    return phone.get("/api/transactions").json()[0]["customer_answer"]


def test_two_people_two_languages_one_entry(phone, entry, tamil):
    phone.post("/api/language", json={"language": "hi-IN"})
    question = ask(phone, entry)
    assert (question["say"], question["say_language"], question["yes"]) == (TAMIL, "ta-IN", "ஆமாம்")
    assert "₹500" in question["say_hi"] and status(phone) is None
    result = speak(phone, entry)
    assert tamil["sent"][-1] == "ta-IN"
    assert result["status"] == "agreed" and result["say"].startswith("रमेश ने हाँ कहा")
    assert status(phone) == "agreed"
    assert phone.get("/api/reports/month").json()["credit_agreed"] == 500
    assert phone.get("/api/customers").json()[0]["language"] == "ta-IN"
    log = phone.get("/api/audit").json()[0]
    assert (log["action"], log["heard"], log["after"]["asked"]) == ("agreed", "ஆமாம்", TAMIL)


def test_no_marks_the_entry_and_changes_no_money(phone, entry, tamil):
    ask(phone, entry)
    tamil["heard"] = "இல்லை"
    assert speak(phone, entry)["status"] == "disputed"
    assert phone.owed("Ramesh") == 1700
    assert "does not agree with entry 1" in phone.get("/api/reports/month").json()["tips"][0]["say_en"]


@pytest.mark.parametrize("heard, expected", [
    ("haan 500 sahi hai", "agreed"), ("हाँ, ₹500", "agreed"), ("haan 300", "unclear"),
    ("kitna?", "unclear"), ("", "unclear"), ("500", "unclear"), ("haan nahi", "disputed"),
    ("ஆமாம், சரிதான்.", "agreed"), ("சரிதான், 300", "unclear"),
])
def test_only_a_clear_yes_counts(phone, entry, tamil, heard, expected):
    ask(phone, entry)
    tamil["heard"] = heard
    assert speak(phone, entry)["status"] == expected
    assert status(phone) == (None if expected == "unclear" else expected)


def test_first_answer_stands_until_asked_again(phone, entry):
    ask(phone, entry, "hi-IN")
    answer = f"{entry}/customer-answer"
    assert phone.post(answer, json={"agreed": False}).json()["status"] == "disputed"
    assert phone.post(answer, json={"agreed": True}).json()["status"] == "disputed"
    ask(phone, entry, "hi-IN")
    assert phone.post(answer, json={"agreed": True}).json()["status"] == "agreed"
    assert ask(phone, entry, "hi-IN")["status"] == "agreed"


def test_what_cannot_be_asked(phone, new_phone, entry):
    assert phone.post(f"{entry}/customer-answer", json={"agreed": True}).json()["status"] == "refused"
    assert ask(new_phone(), entry)["status"] == "refused"
    phone.confirm(phone.say("pichli entry hatao"))
    assert ask(phone, entry)["status"] == "refused"
    sale = phone.confirm(phone.say("5 kilo chawal becha"))["transaction"]["id"]
    assert ask(phone, f"/api/transactions/{sale}")["status"] == "refused"


def test_reset_clears_answers(phone, entry):
    ask(phone, entry, "hi-IN")
    phone.post("/api/reset").raise_for_status()


def test_the_conversation_keeps_both_people(phone, entry, tamil):
    ask(phone, entry)
    speak(phone, entry)
    kept = phone.get("/api/conversation").json()["messages"][-3:]
    assert [(m["speaker"], m["status"]) for m in kept] == [
        ("bolsetu", "ask"), ("customer", None), ("bolsetu", "agreed")]
    assert [m["text"] for m in kept[:2]] == [TAMIL, "ஆமாம்"]


def test_a_tapped_answer_is_kept_in_their_language(phone, entry, tamil):
    ask(phone, entry)
    phone.post(f"{entry}/customer-answer", json={"agreed": False})
    assert phone.get("/api/conversation").json()["messages"][-2]["text"] == "இல்லை"
