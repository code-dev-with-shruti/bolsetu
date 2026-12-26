"""The conversation as a LangGraph graph.

    listen -> save | cancel | nothing_waiting | understand
    understand -> decide
    every path -> translate -> done

One turn runs the graph once. What must survive until the next turn (an open question, or an
entry waiting for a yes) is kept in the database, so a restart loses nothing.
"""
import logging
from typing import Any, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError
from sqlalchemy import select

from . import ai, assistant, ledger
from .assistant import EXPIRES, Turn, words, yes_or_no
from .db import session
from .intents import Request
from .languages import NO
from .models import ConversationSession, PendingAction, now

log = logging.getLogger("uvicorn.error")


class State(TypedDict, total=False):
    shop: ConversationSession
    text: str
    language: str
    pending_id: Optional[str]
    question: Optional[dict]
    next: str
    request: Optional[Request]
    reply: dict[str, Any]


def listen(state: State):
    """Load what was going on, and choose the path."""
    shop, text = state["shop"], state["text"]
    with session() as db:
        pending = db.scalar(select(PendingAction).where(
            PendingAction.session_id == shop.id, PendingAction.status == "pending",
            PendingAction.created_at > now() - EXPIRES))
        row = db.get(ConversationSession, shop.id)
        question = row.open_question if row.updated_at > now() - EXPIRES else None

    answer = yes_or_no(text)
    if pending and answer is not None:
        return {"next": "save" if answer else "cancel", "pending_id": pending.id}
    if pending and set(words(text)) & NO:  # "Nahi, 300 likho" corrects what was read back.
        question = {"text": pending.heard, "asked": "Should I save this?"}
    elif not pending and not question and answer is not None:
        return {"next": "nothing_waiting"}
    return {"next": "understand", "question": question}


def save(state: State):
    return {"reply": assistant.confirm(state["shop"], state["pending_id"])}


def cancel(state: State):
    return {"reply": assistant.cancel(state["shop"], state["pending_id"])}


def nothing_waiting(state: State):
    return {"reply": assistant.reply("answer", "अभी कोई एंट्री बाकी नहीं है। बोलिए, क्या लिखना है?",
                                     "Nothing is waiting for a yes. What should I write down?")}


def understand(state: State):
    """The only step that uses the language model. It cannot save anything."""
    shop_id = state["shop"].business_id
    with session() as db:
        customers, products = ledger.customers(db, shop_id), ledger.products(db, shop_id)
    try:
        return {"request": ai.understand(state["text"], state["question"], customers, products)}
    except ValidationError as exc:
        log.warning("Model reply rejected: %s", exc)
        return {"request": None}


def decide(state: State):
    """Check the request against the records, then answer, ask, or read it back for a yes."""
    shop, question, req = state["shop"], state["question"], state["request"]
    text = f"{question['text']} / {state['text']}" if question else state["text"]
    with session() as db:
        # Anything other than a yes means the last read-back no longer stands.
        assistant.drop_pending(db, shop.id, "replaced")
        db.get(ConversationSession, shop.id).open_question = None
        turn = Turn(db, shop, text, question)
        if req is None:
            return {"reply": turn.ask("समझ नहीं आया, फिर से बोलिए।",
                                      "I did not get that. Please say it again.")}
        try:
            return {"reply": assistant.respond(turn, req)}
        except ledger.RecordError as exc:
            return {"reply": assistant.refused(exc)}


def translate(state: State):
    return {"reply": ai.in_language(state["reply"], state["language"])}


def build():
    graph = StateGraph(State)
    for node in (listen, save, cancel, nothing_waiting, understand, decide, translate):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "listen")
    graph.add_conditional_edges("listen", lambda state: state["next"],
                                ["save", "cancel", "nothing_waiting", "understand"])
    graph.add_edge("understand", "decide")
    for node in ("save", "cancel", "nothing_waiting", "decide"):
        graph.add_edge(node, "translate")
    graph.add_edge("translate", END)
    return graph.compile()


conversation = build()


def handle(shop, text, language="hi-IN"):
    """Answer one spoken or typed request. `shop` is the caller's ConversationSession."""
    return conversation.invoke({"shop": shop, "text": text, "language": language})["reply"]
