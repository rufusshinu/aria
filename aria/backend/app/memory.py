"""Personal memory: extraction, conflict handling, sensitivity and retrieval."""
import hashlib
import math
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import is_sqlite
from .models import EMBED_DIM, Memory, User
from .security import decrypt, encrypt

CATEGORIES = ["profile", "communication", "education", "career", "routine", "goals",
              "interests", "productivity", "wellness", "finance", "business", "assistant", "other"]

SENSITIVE = re.compile(
    r"\b(health|diagnos\w*|disease|illness|medicat\w*|medicine|therap\w*|depress\w*|anxi\w*|diabet\w*|asthma|"
    r"allerg\w*|pregnan\w*|disabilit\w*|salary|income|debt|loan|bank|password|pin code|aadhaar|passport|"
    r"religio\w*|caste|politic\w*|sexual\w*|criminal)\b", re.I)
# Never stored, even with sensitive memory switched on.
SECRETS = re.compile(r"\b(password|passcode|pin|otp|cvv|api[ _-]?key|card number)\b.{0,20}?(\bis\b|:|=)|\b(?:\d[ -]?){12,19}\b", re.I)

# Keys where only one value can be true at a time: a new value replaces the old.
SINGLE = {"name", "location", "occupation", "study", "wake_time", "sleep_time", "work_hours",
          "explanation_style", "tone", "age"}

# (regex, key, category, template)
PATTERNS = [
    (r"\b(?:my name is|call me) ([A-Z][\w'-]+)", "name", "profile", "Name: {0}"),
    (r"\bi am (\d{1,2}) years old|\bi'm (\d{1,2}) years old", "age", "profile", "Age: {0}"),
    (r"\bi (?:live|stay) in ([^.,;!?]+)", "location", "profile", "Lives in {0}"),
    (r"\bi(?: am|'m) (?:a |an )?((?:[\w-]+ ){0,3}(?:student|engineer|developer|designer|teacher|doctor|nurse|manager|freelancer|founder|accountant))\b", "occupation", "profile", "Is a {0}"),
    (r"\b(?:i(?: am|'m) )?(?:studying|pursuing|i study) (?!(?:best|better|from|at|for|in the|every|daily|late|early|well|hard|until|till|during|when)\b)([^.,;!?]+)", "study", "education", "Studying {0}"),
    (r"\bi (?:usually )?wake(?: up)? (?:at|around) (\d{1,2}(?::\d{2})? ?(?:am|pm)?)", "wake_time", "routine", "Wakes up at {0}"),
    (r"\bi (?:usually )?(?:sleep|go to bed) (?:at|around) (\d{1,2}(?::\d{2})? ?(?:am|pm)?)", "sleep_time", "routine", "Goes to bed at {0}"),
    (r"\bi (?:work|study|am (?:most )?productive|like to work)[^.;!?]*?from (\d{1,2}(?::\d{2})? ?(?:am|pm)?) (?:to|till|until|-) ?(\d{1,2}(?::\d{2})? ?(?:am|pm)?)", "work_hours", "productivity", "Preferred working hours: {0} to {1}"),
    (r"\bi (?:want|aim|plan|hope) to ([^.;!?]+)", None, "goals", "Wants to {0}"),
    (r"\bmy goal is (?:to )?([^.;!?]+)", None, "goals", "Goal: {0}"),
    (r"\bi (?:really )?(?:like|love|enjoy) ([^.;!?]+)", None, "interests", "Likes {0}"),
    (r"\bi (?:hate|dislike|don't like|do not like) ([^.;!?]+)", None, "interests", "Dislikes {0}"),
    (r"\bi prefer ([^.;!?]+)", None, "communication", "Prefers {0}"),
    (r"\b(?:explain|teach) (?:things |it |to me )*(simply|in detail|step by step|with examples)", "explanation_style", "communication", "Explain things {0}"),
    (r"\bbe (more )?(casual|formal|concise|brief|friendly|direct|motivating)\b", "tone", "assistant", "Preferred tone: {1}"),
    (r"\bmy (business|company|shop|startup) ([^.;!?]+)", None, "business", "Their {0} {1}"),
]


def embed(text: str) -> list[float]:
    """Local, private lexical embedding (hashed words and trigrams). Not a neural model."""
    vec = [0.0] * EMBED_DIM
    words = re.findall(r"[a-z0-9]+", text.lower())
    grams = [(w, 2.0) for w in words] + [(f"#{w}#"[i:i + 3], 1.0) for w in words for i in range(len(w))]
    for gram, weight in grams:
        h = int.from_bytes(hashlib.blake2b(gram.encode(), digest_size=8).digest(), "big")
        vec[h % EMBED_DIM] += weight if (h >> 32) & 1 else -weight
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def extract(text: str) -> list[dict]:
    found = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text.replace("’", "'")):
        if sentence.strip().endswith("?"):
            continue
        for pattern, key, category, template in PATTERNS:
            for m in re.finditer(pattern, sentence, re.I):
                groups = [g.strip() for g in m.groups() if g]
                if not groups:
                    continue
                if key == "tone":
                    content = f"Preferred tone: {groups[-1].lower()}"
                elif key == "name" and not groups[0][0].isupper():
                    continue
                else:
                    groups[0] = re.split(r"\s+(?:and i|but i|and my|because|so that)\b", groups[0])[0]
                    content = template.format(*groups)
                found.append({"key": key, "category": category, "content": content[:400]})
    return found


def serialise(m: Memory) -> dict:
    return {"id": m.id, "category": m.category, "key": m.key, "content": decrypt(m.content),
            "sensitive": m.sensitive, "confidence": m.confidence, "status": m.status,
            "source": m.source, "updated_at": m.updated_at.isoformat() + "Z"}


def active(db: Session, user: User) -> list[Memory]:
    return list(db.scalars(select(Memory).where(Memory.user_id == user.id, Memory.status == "active")
                           .order_by(Memory.updated_at.desc(), Memory.id.desc())))


def remember(db: Session, user: User, content: str, category: str = "other", key: str | None = None,
             source: str = "manual", confidence: str = "confirmed") -> tuple[str, Memory | None]:
    """Store one fact. Returns (outcome, memory). Outcome explains what happened."""
    content = content.strip()
    if not content:
        return "empty", None
    if SECRETS.search(content):
        return "refused_secret", None
    sensitive = bool(SENSITIVE.search(content))
    if sensitive and source != "manual" and not user.settings.get("allow_sensitive"):
        return "needs_permission", None
    existing = active(db, user)
    for m in existing:
        if decrypt(m.content).lower() == content.lower():
            if confidence == "confirmed":
                m.confidence = "confirmed"
            return "known", m
    replaced = [m for m in existing if key in SINGLE and m.key == key]
    # A guess must never overwrite something the user told us.
    if confidence == "assumed" and any(m.confidence == "confirmed" for m in replaced):
        return "conflict", None
    for m in replaced:
        m.status = "superseded"
    memory = Memory(user_id=user.id, content=encrypt(content) if sensitive else content, sensitive=sensitive,
                    category=category if category in CATEGORIES else "other", key=key, source=source,
                    confidence=confidence, embedding=None if sensitive else embed(content))
    db.add(memory)
    db.flush()
    return ("updated" if replaced else "saved"), memory


def learn_from(db: Session, user: User, text: str, source: str = "chat") -> list[dict]:
    if not user.settings.get("remember", True):
        return []
    results = []
    for fact in extract(text):
        outcome, memory = remember(db, user, fact["content"], fact["category"], fact["key"], source)
        if outcome in ("saved", "updated", "needs_permission"):
            results.append({"outcome": outcome, "content": fact["content"],
                            "id": memory.id if memory else None})
    return results


def search(db: Session, user: User, query: str, limit: int = 6, include_sensitive: bool = False) -> list[Memory]:
    q = embed(query)
    where = [Memory.user_id == user.id, Memory.status == "active"]
    if not include_sensitive:
        where.append(Memory.sensitive.is_(False))
    if is_sqlite:
        rows = db.scalars(select(Memory).where(*where)).all()
        scored = [(sum(a * b for a, b in zip(q, m.embedding)) if m.embedding else 0.0, m) for m in rows]
        scored.sort(key=lambda s: s[0], reverse=True)
        return [m for score, m in scored[:limit] if score > 0.08]
    distance = Memory.embedding.cosine_distance(q)
    return list(db.scalars(select(Memory).where(*where, Memory.embedding.is_not(None), distance < 0.92)
                           .order_by(distance).limit(limit)))
