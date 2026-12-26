# BolSetu

A shopkeeper speaks, and the khata writes itself. BolSetu hears an everyday sentence such as
"Ramesh ne 500 ka udhaar liya", reads the entry back in Hindi, and saves it only after a yes.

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

## How Sarvam is used

1. Saaras v4 turns the recording into text.
2. Sarvam 105B picks one of nine allowed intents and the customer, product and amount.
3. `store.py` checks that against the shop's records. The model never touches the database.
4. Bulbul v4 Flash speaks the question, and after a yes, the new balance.

## Try saying

- Ramesh ne 500 rupaye ka udhaar liya
- Ramesh ne 500 diye (it asks what the money was for)
- 20 kilo chawal aaya hai
- 5 kilo gud stock mein daalo (a new item is added to the list)
- 5 kilo chawal becha
- Sunita ka kitna udhaar hai?

## Current limits

This is a hackathon prototype with demo data: three customers, one shop, no login.
New items can be added by voice. New customers cannot yet.
Spoken replies are in Hindi. Recordings go to Sarvam for transcription and are not stored by the app.
