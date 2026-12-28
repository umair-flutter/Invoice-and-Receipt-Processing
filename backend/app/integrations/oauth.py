"""Shared OAuth2 token storage + refresh for QuickBooks and Xero."""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import Integration
from ..security import decrypt, encrypt


class IntegrationError(Exception):
    pass


class AttachmentError(IntegrationError):
    """The bill was created but the file could not be attached."""

    def __init__(self, external_id: str, message: str):
        super().__init__(message)
        self.external_id = external_id


def basic_auth(client_id: str, secret: str) -> str:
    return "Basic " + base64.b64encode(f"{client_id}:{secret}".encode()).decode()


def get_integration(db: Session, provider: str) -> Optional[Integration]:
    return db.scalar(select(Integration).where(Integration.provider == provider))


def save_tokens(db: Session, provider: str, tenant_id: str, tokens: dict, tenant_name: str | None = None) -> Integration:
    row = get_integration(db, provider)
    expires = datetime.now(timezone.utc) + timedelta(seconds=int(tokens.get("expires_in", 3600)) - 60)
    if row is None:
        row = Integration(provider=provider, tenant_id=tenant_id, access_token="", refresh_token="", expires_at=expires)
        db.add(row)
    row.tenant_id = tenant_id
    row.tenant_name = tenant_name or row.tenant_name
    row.access_token = encrypt(tokens["access_token"])
    if tokens.get("refresh_token"):
        row.refresh_token = encrypt(tokens["refresh_token"])
    row.expires_at = expires
    db.commit()
    return row


def access_token(db: Session, provider: str, token_url: str, client_id: str, secret: str) -> tuple[str, str]:
    """Return (access_token, tenant_id), refreshing if expired."""
    row = get_integration(db, provider)
    if row is None:
        raise IntegrationError(f"{provider} is not connected. Connect it in Settings.")
    expires_at = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    if expires_at > datetime.now(timezone.utc):
        return decrypt(row.access_token), row.tenant_id
    resp = httpx.post(
        token_url,
        headers={"Authorization": basic_auth(client_id, secret), "Accept": "application/json",
                 "Content-Type": "application/x-www-form-urlencoded"},
        data={"grant_type": "refresh_token", "refresh_token": decrypt(row.refresh_token)},
        timeout=30,
    )
    if resp.status_code != 200:
        raise IntegrationError(f"{provider} token refresh failed ({resp.status_code}). Reconnect in Settings.")
    save_tokens(db, provider, row.tenant_id, resp.json())
    return resp.json()["access_token"], row.tenant_id
