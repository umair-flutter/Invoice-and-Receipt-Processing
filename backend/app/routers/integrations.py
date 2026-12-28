"""Connect / disconnect QuickBooks and Xero, list expense accounts (categories)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import Integration, audit, get_db, get_runtime
from ..integrations import quickbooks, xero
from ..integrations.oauth import IntegrationError
from ..integrations.sync import provider_client
from ..security import Principal, get_principal, require

router = APIRouter(prefix="/integrations", tags=["integrations"])
settings = get_settings()
_accounts_cache: dict[str, tuple[datetime, list]] = {}


def _state(provider: str, email: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=15)
    return jwt.encode({"p": provider, "e": email, "exp": exp, "scope": "oauth_state"}, settings.jwt_secret, "HS256")


def _check_state(state: str, provider: str) -> str:
    try:
        data = jwt.decode(state, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise HTTPException(400, "OAuth state expired or invalid; try connecting again") from exc
    if data.get("scope") != "oauth_state" or data.get("p") != provider:
        raise HTTPException(400, "OAuth state mismatch")
    return data["e"]


@router.get("")
def status(db: Session = Depends(get_db), _: Principal = Depends(get_principal)):
    rows = {r.provider: r for r in db.scalars(select(Integration)).all()}
    return {
        "active_provider": get_runtime(db, "accounting_provider"),
        "providers": {
            name: {
                "configured": bool(cid),
                "connected": name in rows,
                "tenant_name": rows[name].tenant_name if name in rows else None,
                "connected_at": rows[name].connected_at if name in rows else None,
            }
            for name, cid in (("quickbooks", settings.qbo_client_id), ("xero", settings.xero_client_id))
        },
    }


@router.get("/{provider}/connect")
def connect(provider: str, p: Principal = Depends(require("admin"))):
    try:
        if provider == "quickbooks":
            return {"url": quickbooks.authorize_url(_state(provider, p.email))}
        if provider == "xero":
            return {"url": xero.authorize_url(_state(provider, p.email))}
    except IntegrationError as exc:
        raise HTTPException(400, str(exc)) from exc
    raise HTTPException(404, "Unknown provider")


@router.get("/quickbooks/callback", include_in_schema=False)
def qbo_callback(code: str = Query(...), state: str = Query(...), realmId: str = Query(...),
                 db: Session = Depends(get_db)):
    email = _check_state(state, "quickbooks")
    try:
        quickbooks.exchange_code(db, code, realmId)
    except IntegrationError as exc:
        return RedirectResponse(f"{settings.frontend_url}/settings?error={exc}")
    audit(db, "integration_connected", None, email, provider="quickbooks")
    db.commit()
    return RedirectResponse(f"{settings.frontend_url}/settings?connected=quickbooks")


@router.get("/xero/callback", include_in_schema=False)
def xero_callback(code: str = Query(...), state: str = Query(...), db: Session = Depends(get_db)):
    email = _check_state(state, "xero")
    try:
        xero.exchange_code(db, code)
    except IntegrationError as exc:
        return RedirectResponse(f"{settings.frontend_url}/settings?error={exc}")
    audit(db, "integration_connected", None, email, provider="xero")
    db.commit()
    return RedirectResponse(f"{settings.frontend_url}/settings?connected=xero")


@router.delete("/{provider}")
def disconnect(provider: str, db: Session = Depends(get_db), p: Principal = Depends(require("admin"))):
    row = db.scalar(select(Integration).where(Integration.provider == provider))
    if row:
        db.delete(row)
        audit(db, "integration_disconnected", None, p.email, provider=provider)
        db.commit()
    _accounts_cache.pop(provider, None)
    return {"ok": True}


@router.get("/accounts")
def accounts(refresh: bool = False, db: Session = Depends(get_db), _: Principal = Depends(get_principal)):
    """Expense accounts from the connected ledger; used as categories in the review screen."""
    provider = get_runtime(db, "accounting_provider")
    cached = _accounts_cache.get(provider)
    if cached and not refresh and cached[0] > datetime.now(timezone.utc):
        return {"provider": provider, "accounts": cached[1]}
    try:
        _, client = provider_client(db, provider)
        rows = client.expense_accounts()
    except IntegrationError as exc:
        return {"provider": provider, "accounts": [], "error": str(exc)}
    _accounts_cache[provider] = (datetime.now(timezone.utc) + timedelta(minutes=30), rows)
    return {"provider": provider, "accounts": rows}
