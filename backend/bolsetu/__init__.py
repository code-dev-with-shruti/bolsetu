"""BolSetu: a voice-first khata for small shops.

A sentence travels through these files, in this order:

    api         receives the voice or the typed words
    ai, sarvam  turn speech into text, and text into one of the actions in intents
    graph       decides the next step, and assistant carries it out
    ledger      saves the entry, after a yes
    agreement   asks the customer, in their own language
    reports     adds up the week, month or year
"""
