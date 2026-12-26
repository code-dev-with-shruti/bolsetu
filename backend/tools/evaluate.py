"""Score how well BolSetu understands a set of shop phrases in several languages.

    python -m tools.evaluate             shows the estimated cost and asks before spending credits
    python -m tools.evaluate --practice  free, scores the keyword matcher used in practice mode
    python -m tools.evaluate --voices    says one sentence in all 11 languages, saved in your BolSetu folder

This tests understanding of written phrases. It does not test speech recognition.
The phrases are in tests/phrases.json.
"""
import json
import sys

from sarvamai.core.api_error import ApiError

from bolsetu import ai, config, db, ledger
from bolsetu.intents import Request
from bolsetu.languages import LANGUAGES

PHRASES = json.loads((config.BACKEND / "tests" / "phrases.json").read_text(encoding="utf-8"))
CUSTOMERS = [{"id": i, "name": name, "name_hi": hi}
             for i, (name, hi, _) in enumerate(ledger.DEMO_CUSTOMERS, 1)]
PRODUCTS = [{"id": i, "name": p[0], "name_hi": p[1], "unit": p[2]}
            for i, p in enumerate(ledger.DEMO_PRODUCTS, 1)]
VOICE_SENTENCE = "Add ₹500 credit to Ramesh's khata?"
CREDITS_PER_PHRASE = 0.02  # About 1,500 tokens in and 100 out, rounded up.


def simplify(req: Request):
    got = req.model_dump()
    got["customer"] = next((c["name"] for c in CUSTOMERS if c["id"] == req.customer_id), None)
    got["product"] = next((p["name"] for p in PRODUCTS if p["id"] == req.product_id), None)
    return got


def ask_first(what, credits):
    print(f"{what} and uses about {credits:.1f} credits.")
    if input("Type yes to continue: ").strip().lower() != "yes":
        raise SystemExit("Nothing was sent.")


def voices():
    folder = config.DATA / "voices"
    folder.mkdir(exist_ok=True)
    hindi = {"say": "रमेश के खाते में ₹500 का उधार लिख दूँ?", "say_en": VOICE_SENTENCE}
    for code in LANGUAGES:
        reply = ai.in_language(hindi, code)
        if reply["say_language"] != code:
            print("MISS", code, "was not translated")
            continue
        try:
            (folder / f"{code}.wav").write_bytes(ai.speak(reply["say"], code))
            print("ok  ", code, reply["say"])
        except ApiError as exc:
            print("MISS", code, exc.status_code, exc.body)


def main():
    if "--practice" in sys.argv:
        config.MODE = "practice"
    elif config.MODE != "live":
        raise SystemExit("Practice mode is on. Set BOLSETU_MODE=live in .env, or add --practice.")
    db.init()
    if "--voices" in sys.argv:
        ask_first(f"This says one sentence in {len(LANGUAGES)} languages",
                  len(VOICE_SENTENCE) * (0.002 * len(LANGUAGES) + 0.002 * (len(LANGUAGES) - 2)))
        return voices()
    if config.MODE == "live":
        ask_first(f"This sends {len(PHRASES)} phrases to Sarvam", len(PHRASES) * CREDITS_PER_PHRASE)

    intents = correct = 0
    for phrase in PHRASES:
        try:
            got = simplify(ai.understand(phrase["say"], None, CUSTOMERS, PRODUCTS))
        except ValueError as exc:  # The reply did not fit the schema.
            got = {"intent": f"rejected: {exc}"}
        wrong = {k: got.get(k) for k, v in phrase["want"].items() if got.get(k) != v}
        intents += "intent" not in wrong
        correct += not wrong
        print("ok  " if not wrong else "MISS", phrase["say"],
              "" if not wrong else f"\n       wanted {phrase['want']}\n       got    {wrong}")
    print(f"\nRight intent: {intents} of {len(PHRASES)}. Everything right: {correct} of {len(PHRASES)}.")


if __name__ == "__main__":
    main()
