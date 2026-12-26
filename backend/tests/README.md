# Tests

From the main folder: `python -m pytest backend`. They never contact Sarvam, so they use no credits.

| File | What it protects |
| --- | --- |
| `test_shop.py` | Whole conversations, from the words to the saved record |
| `test_agreement.py` | The customer's yes, no, or unclear answer |
| `test_typed.py` | Typed entries, corrections and comments |
| `test_costs.py` | Rent, staff and other running costs |
| `test_reports.py` | Week, month and year totals, and profit |
| `test_conversation.py` | The conversation survives a restart |
| `test_credits.py` | The daily credit limit, and what happens if Sarvam fails |
| `test_sarvam.py` | What is sent to Sarvam, and what it costs |

`phrases.json` holds the phrases that `tools/evaluate.py` scores.
