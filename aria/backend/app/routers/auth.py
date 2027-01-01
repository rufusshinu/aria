import time
from collections import defaultdict
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..actions import audit
from ..config import COOKIE_SECURE
from ..db import get_db
from ..deps import COOKIE, SESSION_DAYS, current_user, request_token, start_session
from ..models import AuthSession, User
from ..schemas import Strict
from ..security import hash_password, new_token, token_hash, verify_password

router = APIRouter(prefix="/api", tags=["account"])
EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
DEFAULTS = {"level": 3, "ai_consent": False, "remember": True, "allow_sensitive": False,
            "theme": "dark", "speak_replies": False, "voice": "", "rate": 1.0, "language": "en-IN",
            "budget": 0, "currency": "₹", "auto_plan": True}
_failures: dict[str, list[float]] = defaultdict(list)


class Register(Strict):
    name: str = Field(min_length=1, max_length=80)
    email: str = Field(pattern=EMAIL, max_length=254)
    password: str = Field(min_length=8, max_length=200)
    timezone: str = Field("UTC", max_length=64)


class Login(Strict):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    timezone: str = Field("UTC", max_length=64)


class SettingsIn(Strict):
    level: int | None = Field(None, ge=1, le=4)
    ai_consent: bool | None = None
    remember: bool | None = None
    allow_sensitive: bool | None = None
    theme: Literal["dark", "light"] | None = None
    speak_replies: bool | None = None
    voice: str | None = Field(None, max_length=120)
    rate: float | None = Field(None, ge=0.5, le=2)
    language: str | None = Field(None, max_length=12)
    budget: float | None = Field(None, ge=0, le=1e10)
    currency: str | None = Field(None, max_length=4)
    auto_plan: bool | None = None


class DeleteAccount(Strict):
    password: str


def public(user: User) -> dict:
    return {"id": user.id, "name": user.name, "email": user.email, "onboarded": user.onboarded,
            "timezone": user.timezone, "settings": {**DEFAULTS, **(user.settings or {})}}


def _sign_in(db: Session, response: Response, user: User) -> dict:
    token = new_token()
    start_session(db, user, token)
    db.commit()
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True,
                        samesite="strict", secure=COOKIE_SECURE)
    return {"user": public(user), "token": token}


@router.post("/auth/register", status_code=201)
def register(body: Register, response: Response, db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists")
    user = User(email=email, name=body.name, password_hash=hash_password(body.password),
                timezone=body.timezone, settings=dict(DEFAULTS))
    db.add(user)
    db.flush()
    audit(db, user, "security", "Account created")
    return _sign_in(db, response, user)


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response, db: Session = Depends(get_db)):
    key = f"{request.client.host if request.client else ''}|{body.email.lower()}"
    now = time.time()
    _failures[key] = [t for t in _failures[key] if now - t < 300]
    if len(_failures[key]) >= 5:
        raise HTTPException(429, "Too many attempts. Try again in a few minutes.")
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not verify_password(body.password, user.password_hash):
        _failures[key].append(now)
        raise HTTPException(401, "Incorrect email or password")
    _failures.pop(key, None)
    user.timezone = body.timezone
    audit(db, user, "security", "Signed in")
    return _sign_in(db, response, user)


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request_token(request)
    if token:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == token_hash(token)))
        db.commit()
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return public(user)


@router.patch("/settings")
def update_settings(body: SettingsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    changes = body.model_dump(exclude_none=True)
    user.settings = {**DEFAULTS, **user.settings, **changes}
    privacy = {k: v for k, v in changes.items() if k in ("level", "ai_consent", "remember", "allow_sensitive")}
    if privacy:
        audit(db, user, "permission", "Changed " + ", ".join(f"{k}={v}" for k, v in privacy.items()))
    db.commit()
    return public(user)


@router.post("/account/delete")
def delete_account(body: DeleteAccount, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(403, "Incorrect password")
    db.delete(user)  # every owned table cascades
    db.commit()
    response.delete_cookie(COOKIE)
    return {"deleted": True}
