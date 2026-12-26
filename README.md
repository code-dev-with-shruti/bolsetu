# BolSetu

A shopkeeper speaks, and the khata writes itself. BolSetu hears an everyday sentence such as
"Ramesh ne 500 ka udhaar liya", reads the entry back in Hindi, and saves it only after a yes, spoken or tapped.

## Run it

You need Python 3.10 or newer, Chrome, and a Sarvam API key from https://dashboard.sarvam.ai.

Windows (PowerShell or Command Prompt):

    git clone https://github.com/code-dev-with-shruti/bolsetu.git
    cd bolsetu
    py -m venv .venv
    .venv\Scripts\pip install -r requirements.txt
    copy .env.example .env
    notepad .env
    .venv\Scripts\python app.py

Paste your key after `SARVAM_API_KEY=` and save the file before the last step.

Mac or Linux:

    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    cp .env.example .env        # then paste your key into .env
    .venv/bin/python app.py

Open http://localhost:8000 in Chrome and allow the microphone.

## Credits

BolSetu only calls Sarvam when someone speaks, types a request or needs a new sentence read out.

- `BOLSETU_MODE=practice` in `.env` turns Sarvam off. Type plain Hinglish such as
  "Ramesh ne 500 ka udhaar liya". A simple keyword matcher stands in for the model, with no voice.
- `DAILY_CREDIT_LIMIT=50` stops Sarvam calls for the day at that many credits. Saving still works.
- A plain "haan" or "nahi" is matched in our own code, and a sentence spoken once is kept on disk.
- http://localhost:8000/api/credits shows today's use, estimated from Sarvam's list prices.

## How it works

```mermaid
flowchart LR
    A[Shopkeeper speaks] --> B[Saaras v4<br>speech to text]
    B --> C[Sarvam 105B<br>one allowed intent]
    C --> D{Backend checks<br>names, stock, amounts}
    D -- unclear --> E[Ask a question]
    D -- clear --> F[Read it back]
    F -- haan --> G[(Khata, stock,<br>audit log)]
    E --> H[Bulbul v4 Flash speaks]
    F --> H
    G --> H
    H --> A
```

The model never touches the database. It can only return one of eleven intents with ids and
numbers, and anything else is rejected. The rest is ordinary code:

| File | What it does |
| --- | --- |
| `bolsetu/api.py` | Web API. Lists every endpoint at `/docs`. |
| `bolsetu/assistant.py` | The conversation: ask, read back, yes or no. |
| `bolsetu/ledger.py` | Shop rules. The only code that writes shop records. |
| `bolsetu/ai.py` | Daily limit, spend log and saved speech, around every Sarvam call. |
| `bolsetu/sarvam.py` | The three Sarvam calls. |
| `bolsetu/models.py` | Database tables. |

What keeps the khata right:

- Nothing is saved without a yes, and an entry nobody answers expires after five minutes.
- Confirming twice saves once.
- Balances and stock are worked out from the entries, never typed over.
- A mistake is undone with a new record. The audit log keeps the words, and the values before and after.
- A name that sounds like an existing customer is asked about before a new customer is added.
- Every browser gets its own demo shop.

## Try saying

- Ramesh ne 500 rupaye ka udhaar liya, then "haan" or "nahi, 300 likho"
- Ramesh ne 500 diye (it asks what the money was for)
- Imran ne 2 kilo cheeni udhaar liya (moves the stock and the khata together)
- Farida ne 250 ka udhaar liya (a new customer)
- 5 kilo gud stock mein daalo (a new item)
- Kya khatam ho raha hai?
- Pichli entry hatao

## Tests

    .venv\Scripts\pip install -r requirements-dev.txt
    .venv\Scripts\python -m pytest

The tests never contact Sarvam. `python evaluate.py` scores 40 phrases against the real model.
It shows the cost and asks first.

## PostgreSQL

Records go to a local SQLite file, `shop.db`, unless `DATABASE_URL` points to PostgreSQL:

    pip install -r requirements-postgres.txt
    DATABASE_URL=postgresql://user:password@host/name

`docker compose up --build` starts the app with its own PostgreSQL.

## Current limits

This is a hackathon prototype with demo data. There is no login: a shop belongs to one browser.
Spoken replies are in Hindi. Recordings go to Sarvam for transcription and are not stored by the app.
Spoken replies are stored on the computer running the app. It is not accounting or tax software.
