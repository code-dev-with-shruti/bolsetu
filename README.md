# BolSetu: the khata that writes itself when you speak

"Maine itna nahi liya tha!" Every kirana shop knows this fight. A paper khata holds only the
shopkeeper's word, and most khata apps expect typing.

With BolSetu, the shopkeeper says "Ramesh ne 500 ka udhaar liya", hears it read back, says yes, and it
is saved. BolSetu then reads the entry aloud to the customer in the customer's own language, and they
agree at the counter. **Two people, two languages, one khata.**

**[▶ Play the demo](https://bolsetu.onrender.com/static/demo.mp4)** (1:34, narrated) or **[try BolSetu live](https://bolsetu.onrender.com)**
(no login). The site sleeps when nobody is using it, so the first load can take a minute. If the video is
slow to open, there is a [copy here on GitHub](frontend/demo.mp4), and a [15-second story](docs/story.mp4).

[![The shopkeeper works in English, the customer agreed in Tamil, and the entry is marked "Both agreed"](docs/both-agreed.png)](https://bolsetu.onrender.com/static/demo.mp4)

## What it does

- **Writes udhaar, sales, stock and costs by voice**, or by typing. Nothing is saved without a yes.
- **Asks the customer too**, in any of 11 languages. A no changes no money and is marked for a talk.
- **Shows how the shop is doing** by week, month or year: sales, profit, costs, stock, and what to do next.

## Built with Sarvam

| Model | What it does here |
| --- | --- |
| Saaras v4 | Hears the shopkeeper and the customer |
| Sarvam 105B | Turns a sentence into one khata entry |
| Mayura v1 | Puts the reply into the customer's language |
| Bulbul v4 Flash | Says it aloud |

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

The model never touches the database. It can only suggest one of twelve actions, and ordinary code
checks the name, stock and amount before asking for a yes.

## Run it

You need Python 3.10 or newer, Chrome, and a Sarvam API key from https://dashboard.sarvam.ai.

Windows (PowerShell or Command Prompt):

    git clone https://github.com/code-dev-with-shruti/bolsetu.git
    cd bolsetu
    py -m venv .venv
    .venv\Scripts\pip install -r backend/requirements.txt
    copy .env.example .env
    notepad .env
    .venv\Scripts\python backend/app.py

Paste your key after `SARVAM_API_KEY=` and save the file before the last step.

Mac or Linux:

    python3 -m venv .venv
    .venv/bin/pip install -r backend/requirements.txt
    cp .env.example .env        # then paste your key into .env
    .venv/bin/python backend/app.py

Open http://localhost:8000 in Chrome and allow the microphone.

No key? Put `BOLSETU_MODE=practice` in `.env` and type instead of speaking.

## Try saying

- Ramesh ne 500 ka udhaar liya, then "haan", then ask Ramesh in Tamil
- Imran ne 2 kilo cheeni udhaar liya (moves the stock and the khata together)
- Dukaan ka kiraya 5000 diya
- Kya khatam ho raha hai?
- Is mahine kitna munafa hua?

## What is in this repo

```
backend/
  app.py            starts BolSetu
  bolsetu/
    api.py          web API, listed at /docs
    graph.py        the conversation, as a LangGraph graph
    assistant.py    what each step of the conversation does
    agreement.py    asks the customer, in their language
    ledger.py       khata rules, and the only code that writes records
    reports.py      week, month and year reports
    sarvam.py       the four Sarvam calls
  tests/            never contact Sarvam
  tools/            set up PostgreSQL, score BolSetu on 53 phrases
frontend/
  index.html        the page
  css/  js/  fonts/
docs/               the video, and how it works in detail
```

Read more in [how BolSetu works, in detail](docs/details.md), or open the [backend](backend/README.md)
and [frontend](frontend/README.md) folders.

## Current limits

This is a hackathon prototype with demo data. There is no login: a shop belongs to one browser. The
customer agrees on the shopkeeper's device, so an entry is a shared record, not legal proof of a debt.
It is not accounting or tax software.
