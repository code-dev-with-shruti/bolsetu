"""Score how well BolSetu understands 40 shop phrases.

    python evaluate.py             shows the estimated cost and asks before spending credits
    python evaluate.py --practice  free, scores the keyword matcher used in practice mode

This tests understanding of written phrases. It does not test speech recognition.
"""
import json
import sys

from bolsetu import ai, config, db, ledger
from bolsetu.intents import Request

PHRASES = json.loads((config.ROOT / "tests" / "phrases.json").read_text(encoding="utf-8"))
CUSTOMERS = [{"id": i, "name": name, "name_hi": hi}
             for i, (name, hi, _) in enumerate(ledger.DEMO_CUSTOMERS, 1)]
PRODUCTS = [{"id": i, "name": p[0], "name_hi": p[1], "unit": p[2]}
            for i, p in enumerate(ledger.DEMO_PRODUCTS, 1)]
CREDITS_PER_PHRASE = 0.02  # About 1,500 tokens in and 100 out, rounded up.


def simplify(req: Request):
    got = req.model_dump()
    got["customer"] = next((c["name"] for c in CUSTOMERS if c["id"] == req.customer_id), None)
    got["product"] = next((p["name"] for p in PRODUCTS if p["id"] == req.product_id), None)
    return got


def main():
    if "--practice" in sys.argv:
        config.MODE = "practice"
    elif config.MODE != "live":
        raise SystemExit("Practice mode is on. Set BOLSETU_MODE=live in .env, or add --practice.")
    else:
        print(f"This sends {len(PHRASES)} phrases to Sarvam and uses about "
              f"{len(PHRASES) * CREDITS_PER_PHRASE:.2f} credits.")
        if input("Type yes to continue: ").strip().lower() != "yes":
            raise SystemExit("Nothing was sent.")
    db.init()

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
