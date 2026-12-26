# BolSetu

A shopkeeper speaks, and the khata writes itself. BolSetu hears an everyday sentence such as
"Ramesh ne 500 ka udhaar liya", reads the entry back in Hindi, and saves it only after a yes, spoken or tapped.

**Two people, two languages, one khata.** A paper khata holds only the shopkeeper's word. BolSetu then
turns to the customer, says the same entry in the customer's own language, and hears their yes or no.
A shopkeeper who speaks Hindi and a customer who speaks Tamil can agree on ₹500 at the counter.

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
    B --> L{listen}
    L -- haan --> S[save]
    L -- nahi --> X[cancel]
    L -- anything else --> C[understand<br>Sarvam 105B]
    C --> D[decide<br>check names, stock, amounts]
    D -- unclear --> Q[Ask a question]
    D -- clear --> F[Read it back]
    S --> G[(Khata, stock,<br>audit log)]
    S --> T[translate<br>Mayura]
    X --> T
    Q --> T
    F --> T
    T --> V[Bulbul v4 Flash speaks]
    V --> A
```

The middle of this picture is a LangGraph graph, in `bolsetu/graph.py`. The model never touches the
database. It can only return one of twelve intents with ids and numbers, and anything else is
rejected. The rest is ordinary code:

| File | What it does |
| --- | --- |
| `bolsetu/api.py` | Web API. Lists every endpoint at `/docs`. |
| `bolsetu/graph.py` | The conversation's steps and the order they run in. |
| `bolsetu/assistant.py` | What each step says and does. |
| `bolsetu/ledger.py` | Shop rules. The only code that writes shop records. |
| `bolsetu/reports.py` | Week, month and year reports, profit and tips. |
| `bolsetu/ai.py` | Daily limit, spend log, saved speech and translations, around every Sarvam call. |
| `bolsetu/sarvam.py` | The four Sarvam calls. |
| `bolsetu/agreement.py` | Asks the customer, in their language. |
| `bolsetu/models.py` | Database tables. |

## The customer agrees too

After an udhaar or a repayment is saved, choose the customer's language and tap "Ask the customer".
The entry and the new total are spoken in that language, and the customer answers by voice or button.

- A clear yes marks the entry "both agreed". The audit log keeps the sentence they heard and their answer.
- A no changes no money. It marks the entry, and the dashboard reminds the shopkeeper to talk to them.
- Anything else, or a yes with a different amount, is asked again. No model decides whether someone agreed.
- An entry can be asked about later, from the speaker button beside it.

The customer uses the shopkeeper's phone, so BolSetu knows what was answered, not who answered. It
is a shared record that prevents quarrels, not legal proof of a debt.

## Typing instead of speaking

Stock, money received and corrections can also be typed in a dialog, with a comment on each entry.
An edit undoes the old entry and writes a new one, so the audit log keeps both. If the customer had
agreed to the old amount, the new one has to be agreed again. Deleting takes two taps and keeps the
entry on the page, marked as removed.

## Dashboard

Sales, profit, credit given and repaid, and goods bought, by week, month or year, each compared with
the same days before. It also says what to do next, such as what to order and who owes the most.

Profit is the selling price minus the average buying price at the time of sale. BolSetu asks for the
buying price once, when a new item arrives. Sales with no known buying price are left out of profit,
and the screen says how much was left out.

Shop costs are taken off that to give profit after costs: rent, stall charges, staff, electricity,
water, raw materials, transport, and anything else the shopkeeper names. They can be spoken or typed,
and count on the day they are paid. A stall that makes what it sells can tick a box, so that raw
materials count as costs and the full sale counts as earnings.

A new shop has nothing to show, so a button fills it with a made-up year. It is labelled as sample data.

## Languages

The shopkeeper can speak any of 11 languages at any time. The menu sets the language BolSetu answers
in. The screen itself is in Hindi or English. A translated reply is used only if every number in it
matches the original. Otherwise BolSetu answers in English.

What keeps the khata right:

- Nothing is saved without a yes, and an entry nobody answers expires after five minutes.
- Confirming twice saves once.
- Balances and stock are worked out from the entries, never typed over.
- A mistake is undone with a new record. The audit log keeps the words, and the values before and after.
- A name that sounds like an existing customer is asked about before a new customer is added.
- Every browser gets its own demo shop.
- The conversation is saved. After a restart it carries on, even in the middle of a question.

## Try saying

- Ramesh ne 500 rupaye ka udhaar liya, then "haan" or "nahi, 300 likho"
- Ramesh ne 500 diye (it asks what the money was for)
- Imran ne 2 kilo cheeni udhaar liya (moves the stock and the khata together)
- Farida ne 250 ka udhaar liya (a new customer)
- 5 kilo gud stock mein daalo (a new item, so it asks what you paid)
- Kya khatam ho raha hai?
- Dukaan ka kiraya 5000 diya
- Is mahine kitna munafa hua?
- Ramesh ne 500 ka udhaar liya, "haan", then ask Ramesh in Tamil
- Pichli entry hatao

## Tests

    .venv\Scripts\pip install -r requirements-dev.txt
    .venv\Scripts\python -m pytest

The tests never contact Sarvam. `python evaluate.py` scores 53 phrases against the real model,
and `python evaluate.py --voices` says one sentence in every language. Both show the cost and ask first.

## Your own database

Shop records are never kept in this folder or in git. With no setup, they go to a file in your home
folder, `BolSetu/shop.db`. To use your own PostgreSQL database instead:

1. Install PostgreSQL from https://www.postgresql.org/download/windows/ and keep the password you choose.
2. Run `.venv\Scripts\python setup_database.py` and type that password when it asks.

This creates a database called `bolsetu`, its tables and its own user, and writes the connection to
`.env`, which git ignores. Open pgAdmin, which comes with PostgreSQL, to look at the tables.

`docker compose up --build` starts the app with a PostgreSQL of its own.

## Current limits

This is a hackathon prototype with demo data. There is no login: a shop belongs to one browser.
Recordings go to Sarvam for transcription and are not stored by the app.
Spoken replies are stored on the computer running the app. It is not accounting or tax software.

## Story video

[video/story.mp4](video/story.mp4) shows BolSetu in 15 seconds, with a real recording of the app. The story voices were made with Kokoro-82M (Apache 2.0), not Sarvam.
