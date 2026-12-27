# How BolSetu works, in detail

The [README](../README.md) is the short version.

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

## What keeps the khata right

- Nothing is saved without a yes, and an entry nobody answers expires after five minutes.
- Confirming twice saves once.
- Balances and stock are worked out from the entries, never typed over.
- A mistake is undone with a new record. The audit log keeps the words, and the values before and after.
- A name that sounds like an existing customer is asked about before a new customer is added.
- Every browser gets its own demo shop.
- The conversation is saved. After a restart it carries on, even in the middle of a question.

## Credits

BolSetu only calls Sarvam when someone speaks, types a request or needs a new sentence read out.

- `BOLSETU_MODE=practice` in `.env` turns Sarvam off. Type plain Hinglish such as
  "Ramesh ne 500 ka udhaar liya". A simple keyword matcher stands in for the model, with no voice.
- `DAILY_CREDIT_LIMIT=50` stops Sarvam calls for the day at that many credits. Saving still works.
- `VISITOR_CREDIT_LIMIT` does the same for each visitor on a public link. It is off on your own computer.
- A plain "haan" or "nahi" is matched in our own code, and a sentence spoken once is kept on disk.
- http://localhost:8000/api/credits shows today's use, estimated from Sarvam's list prices.

## Your own database

Shop records are never kept in git. With no setup, they go to a file in your home folder,
`BolSetu/shop.db`. To use your own PostgreSQL database instead:

1. Install PostgreSQL from https://www.postgresql.org/download/windows/ and keep the password you choose.
2. In the `backend` folder, run `..\.venv\Scripts\python -m tools.setup_database` and type that password when it asks.

This creates a database called `bolsetu`, its tables and its own user, and writes the connection to
`.env`, which git ignores. Open pgAdmin, which comes with PostgreSQL, to look at the tables.

## Put it online

[Deploy to Render](https://render.com/deploy?repo=https://github.com/code-dev-with-shruti/bolsetu) reads
`render.yaml` and creates the app and a PostgreSQL database on the free plan. Render asks for your
Sarvam key; it stays there, not in this repo. Everyone together can use 100 credits a day, and one
visitor 10. The app sleeps after 15 quiet minutes and then takes about a minute to open. The free
database expires after 30 days.

## Tests

    .venv\Scripts\pip install -r backend/requirements-dev.txt
    .venv\Scripts\python -m pytest backend

The tests never contact Sarvam. In the `backend` folder, `python -m tools.evaluate` scores 53 phrases against the real model,
and `python -m tools.evaluate --voices` says one sentence in every language. Both show the cost and ask first.
