from datetime import timedelta

from fastapi import Depends, HTTPException, Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .db import get_db
from .models import AuthSession, User, utcnow
from .security import token_hash

COOKIE = "aria_session"
SESSION_DAYS = 14


def request_token(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    return auth[7:] if auth.lower().startswith("bearer ") else request.cookies.get(COOKIE)


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request_token(request)
    session = db.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash(token))) if token else None
    if not session or session.expires_at < utcnow():
        raise HTTPException(401, "Please sign in")
    return db.get(User, session.user_id)


def start_session(db: Session, user: User, token: str) -> None:
    db.execute(delete(AuthSession).where(AuthSession.expires_at < utcnow()))
    db.add(AuthSession(user_id=user.id, token_hash=token_hash(token), expires_at=utcnow() + timedelta(days=SESSION_DAYS)))
