# Backend

Hears the shopkeeper, keeps the khata, and asks the customer. Python, FastAPI, LangGraph and Sarvam.

- `app.py`: starts BolSetu
- `bolsetu/`: the app. [Its first file](bolsetu/__init__.py) lists the path a sentence takes
- `tests/`: [what each test protects](tests/README.md)
- `tools/`: set up PostgreSQL, and score BolSetu on 53 phrases

The language model can only suggest an action. `bolsetu/ledger.py` is the only code that writes
shop records, and it runs only when the shopkeeper says yes or saves a typed entry.
