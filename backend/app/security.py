"""Auth: password hashing, JWT sessions, API-key access for machines, token encryption."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from cryptography.fernet import Fernet
from fastapi import Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import User, get_db

settings = get_settings()
ROLE_RANK = {"viewer": 0, "reviewer": 1, "approver": 2, "admin": 3}


# --- passwords --------------------------------------------------------------
def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return "pbkdf2$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_b64, digest_b64 = stored.split("$")
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return hmac.compare_digest(digest, expected)


# --- JWT --------------------------------------------------------------------
def create_token(user: User, scope: str = "session", minutes: Optional[int] = None) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=minutes or settings.jwt_expire_minutes)
    payload = {"sub": user.id, "email": user.email, "role": user.role, "scope": scope, "exp": exp}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from exc


@dataclass
class Principal:
    id: str
    email: str
    role: str
    approval_limit: Optional[float] = None
    is_machine: bool = False

    def has_role(self, role: str) -> bool:
        return ROLE_RANK.get(self.role, -1) >= ROLE_RANK[role]


MACHINE = Principal(id="machine", email="api-key", role="reviewer", is_machine=True)


def get_principal(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> Principal:
    if x_api_key:
        if hmac.compare_digest(x_api_key, settings.api_key):
            return MACHINE
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid API key")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    payload = decode_token(authorization.split(" ", 1)[1])
    if payload.get("scope") != "session":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong token scope")
    user = db.get(User, payload["sub"])
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User disabled")
    return Principal(id=user.id, email=user.email, role=user.role, approval_limit=user.approval_limit)


def require(role: str):
    def dep(p: Principal = Depends(get_principal)) -> Principal:
        if not p.has_role(role):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Requires role '{role}'")
        return p
    return dep


def file_token_principal(token: str = Query(...), db: Session = Depends(get_db)) -> Principal:
    """Short-lived token in the query string so <iframe>/<img> can load files."""
    payload = decode_token(token)
    if payload.get("scope") not in {"file", "session"}:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong token scope")
    return Principal(id=payload["sub"], email=payload["email"], role=payload["role"])


def ensure_admin_user(db: Session) -> None:
    if db.scalar(select(User).limit(1)) is None:
        db.add(User(email=settings.admin_email, name="Admin", role="admin",
                    password_hash=hash_password(settings.admin_password)))
        db.commit()


# --- token encryption -------------------------------------------------------
def _fernet() -> Fernet:
    key = settings.encryption_key
    if not key:
        key = base64.urlsafe_b64encode(hashlib.sha256(settings.jwt_secret.encode()).digest()).decode()
    return Fernet(key)


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode()
