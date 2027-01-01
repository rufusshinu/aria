"""Chat, onboarding, memory and the action log."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import actions, ai, assistant, memory
from ..db import get_db
from ..deps import current_user
from ..models import Action, Conversation, Memory, Message, User
from ..schemas import MemoryIn, Strict

router = APIRouter(prefix="/api", tags=["assistant"])

QUESTIONS = [
    {"id": "about", "category": "profile", "text": "Tell me about yourself: what you do, where you're based and anything I should know.",
     "example": "My name is Sam. I'm a computer science student. I live in Pune."},
    {"id": "routine", "category": "routine", "text": "What does a normal day look like, and when do you work or study best?",
     "example": "I wake up at 7am and go to bed at 11pm. I study best from 6pm to 10pm."},
    {"id": "goals", "category": "goals", "text": "What are you working towards right now, in study, career or life?",
     "example": "I want to pass my finals. My goal is to get a software internship."},
    {"id": "interests", "category": "interests", "text": "What do you enjoy, and what habits would you like to build?",
     "example": "I love cricket and music. I want to exercise three times a week."},
    {"id": "style", "category": "communication", "text": "How should I talk to you and explain things?",
     "example": "Explain things step by step. Be concise."},
    {"id": "help", "category": "assistant", "text": "What would you most like help with? Add anything about money or business if relevant.",
     "example": "I want to manage my time and keep a monthly budget."},
]


class Answers(Strict):
    answers: dict[str, str]


class Fact(Strict):
    content: str = Field(min_length=1, max_length=400)
    category: str = "other"
    key: str | None = Field(None, max_length=40)


class Confirmed(Strict):
    facts: list[Fact] = Field(max_length=60)


class Upload(Strict):
    name: str = Field(min_length=1, max_length=200)
    data: str = Field(min_length=1, max_length=7_000_000)  # base64, about 5 MB of file


class ChatIn(Strict):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: int | None = None
    via: Literal["text", "voice"] = "text"
    file: Upload | None = None


class MemoryPatch(Strict):
    content: str | None = Field(None, min_length=1, max_length=400)
    category: str | None = None
    confidence: str | None = Field(None, pattern="^(confirmed|assumed)$")


@router.get("/status")
def status(user: User = Depends(current_user)):
    return {**ai.status(), "consent": user.settings.get("ai_consent", False)}


@router.get("/onboarding/questions")
def questions(user: User = Depends(current_user)):
    return QUESTIONS


@router.post("/onboarding/preview")
def preview(body: Answers, user: User = Depends(current_user)):
    """Show what ARIA understood. Nothing is stored until the user confirms."""
    facts, seen = [], set()
    for q in QUESTIONS:
        answer = body.answers.get(q["id"], "").strip()[:2000]
        if not answer:
            continue
        found = memory.extract(answer) or [{"key": None, "category": q["category"], "content": answer[:400]}]
        for fact in found:
            if fact["content"].lower() not in seen:
                seen.add(fact["content"].lower())
                facts.append({**fact, "sensitive": bool(memory.SENSITIVE.search(fact["content"]))})
    return {"facts": facts}


@router.post("/onboarding/confirm")
def confirm(body: Confirmed, user: User = Depends(current_user), db: Session = Depends(get_db)):
    skipped = []
    for fact in body.facts:
        # The user reviewed and ticked each item, which is explicit permission to store it.
        outcome, _ = memory.remember(db, user, fact.content, fact.category, fact.key, source="manual")
        if outcome == "refused_secret":
            skipped.append("A password, PIN or card number was not stored.")
    user.onboarded = True
    actions.audit(db, user, "memory", f"Onboarding saved {len(body.facts) - len(skipped)} item(s)")
    db.commit()
    return {"ok": True, "skipped": skipped}


# ---- memory and profile -------------------------------------------------

def _memory(db, user, memory_id) -> Memory:
    try:
        return actions.owned(db, user, Memory, memory_id)
    except LookupError:
        raise HTTPException(404, "Memory not found")


@router.get("/memories")
def memories(q: str = "", history: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if q:
        rows = memory.search(db, user, q, 20, include_sensitive=True)
    elif history:
        rows = db.scalars(select(Memory).where(Memory.user_id == user.id).order_by(Memory.id.desc())).all()
    else:
        rows = memory.active(db, user)
    return [memory.serialise(m) for m in rows]


@router.post("/memories", status_code=201)
def add_memory(body: MemoryIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    outcome, item = memory.remember(db, user, body.content, body.category, source="manual")
    if not item:
        raise HTTPException(422, "ARIA does not store passwords, PINs or card numbers")
    db.commit()
    return {**memory.serialise(item), "outcome": outcome}


@router.patch("/memories/{memory_id}")
def edit_memory(memory_id: int, body: MemoryPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    item = _memory(db, user, memory_id)
    if body.content:
        if memory.SECRETS.search(body.content):
            raise HTTPException(422, "ARIA does not store passwords, PINs or card numbers")
        item.sensitive = bool(memory.SENSITIVE.search(body.content))
        item.content = memory.encrypt(body.content) if item.sensitive else body.content
        item.embedding = None if item.sensitive else memory.embed(body.content)
        item.confidence = "confirmed"
    if body.category in memory.CATEGORIES:
        item.category = body.category
    if body.confidence:
        item.confidence = body.confidence
    db.commit()
    return memory.serialise(item)


@router.delete("/memories/{memory_id}", status_code=204)
def forget(memory_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(_memory(db, user, memory_id))
    actions.audit(db, user, "memory", "Deleted a memory")
    db.commit()


# ---- chat ---------------------------------------------------------------

def _conversation(db, user, conversation_id) -> Conversation:
    try:
        return actions.owned(db, user, Conversation, conversation_id)
    except LookupError:
        raise HTTPException(404, "Conversation not found")


def _public_meta(meta: dict | None) -> dict:
    meta = dict(meta or {})
    if "file" in meta:  # the browser only needs the name, not the stored text
        meta["file"] = {"name": meta["file"]["name"]}
    return meta


def _message(db: Session, m: Message) -> dict:
    ids = (m.meta or {}).get("action_ids", [])
    acts = db.scalars(select(Action).where(Action.id.in_(ids), Action.user_id == m.user_id).order_by(Action.id)).all() if ids else []
    return {"id": m.id, "role": m.role, "content": m.content, "meta": _public_meta(m.meta),
            "actions": [actions.public(a) for a in acts]}


@router.get("/conversations")
def conversations(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Conversation).where(Conversation.user_id == user.id).order_by(Conversation.id.desc()).limit(50))
    return [{"id": c.id, "title": c.title} for c in rows]


@router.get("/conversations/{conversation_id}")
def conversation(conversation_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _conversation(db, user, conversation_id)
    rows = db.scalars(select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id))
    return [_message(db, m) for m in rows]


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    conv = _conversation(db, user, conversation_id)
    db.execute(delete(Message).where(Message.conversation_id == conv.id))
    db.delete(conv)
    db.commit()


@router.post("/chat")
def chat(body: ChatIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        file = assistant.read_file(body.file.name, body.file.data) if body.file else None
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if body.conversation_id:
        conv = _conversation(db, user, body.conversation_id)
    else:
        title = "Private conversation" if memory.SENSITIVE.search(body.message) or memory.SECRETS.search(body.message) else body.message[:60]
        conv = Conversation(user_id=user.id, title=title)
        db.add(conv)
        db.flush()
    message = assistant.respond(db, user, conv.id, body.message, body.via, file)
    db.commit()
    return {"conversation_id": conv.id, "message": _message(db, message)}


# ---- actions ------------------------------------------------------------

@router.get("/actions")
def action_log(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Action).where(Action.user_id == user.id).order_by(Action.id.desc()).limit(100))
    return [actions.public(a) for a in rows]


@router.post("/actions/{action_id}/{decision}")
def decide(action_id: int, decision: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        action = actions.owned(db, user, Action, action_id)
    except LookupError:
        raise HTTPException(404, "Action not found")
    try:
        if decision == "approve":
            actions.approve(db, user, action)
        elif decision == "reject" and action.status == "pending":
            action.status = "rejected"
        elif decision == "undo":
            actions.undo(db, user, action)
        else:
            raise HTTPException(409, "That is not possible for this action")
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    db.commit()
    return actions.public(action)
