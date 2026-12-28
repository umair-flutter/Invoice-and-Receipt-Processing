"""Spend analytics and the global activity log."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import AuditLog, Invoice, Status, get_db
from ..security import Principal, get_principal, require

router = APIRouter(prefix="/reports", tags=["reports"])

COUNTED = [Status.APPROVED, Status.SYNCED]


def _r(x: float) -> float:
    return round(x, 2)


@router.get("/spend")
def spend(date_from: Optional[date] = None, date_to: Optional[date] = None,
          currency: Optional[str] = None, top: int = Query(10, ge=1, le=100),
          db: Session = Depends(get_db), _: Principal = Depends(get_principal)):
    """Approved spend grouped by vendor, category and month (one currency at a time)."""
    stmt = select(Invoice).where(Invoice.status.in_(COUNTED), Invoice.total.is_not(None))
    if date_from:
        stmt = stmt.where(Invoice.invoice_date >= date_from)
    if date_to:
        stmt = stmt.where(Invoice.invoice_date <= date_to)
    rows = db.scalars(stmt).all()

    by_currency: dict[str, float] = defaultdict(float)
    for inv in rows:
        by_currency[inv.currency or "?"] += inv.total or 0
    currencies = sorted(by_currency, key=lambda c: -by_currency[c])
    cur = (currency or (currencies[0] if currencies else "USD")).upper()
    rows = [i for i in rows if (i.currency or "?") == cur]

    vendors: dict[str, dict] = {}
    cats: dict[str, dict] = {}
    months: dict[str, dict] = {}
    tax = 0.0
    for inv in rows:
        t = inv.total or 0
        tax += inv.tax or 0
        v = vendors.setdefault(inv.vendor_name or "Unknown", {"name": inv.vendor_name or "Unknown",
                                                              "vendor_id": inv.vendor_id, "total": 0.0, "count": 0})
        v["total"] += t
        v["count"] += 1
        c = cats.setdefault(inv.category_name or "Uncategorised",
                            {"name": inv.category_name or "Uncategorised", "total": 0.0, "count": 0})
        c["total"] += t
        c["count"] += 1
        key = (inv.invoice_date or inv.created_at.date()).strftime("%Y-%m")
        m = months.setdefault(key, {"month": key, "total": 0.0, "count": 0})
        m["total"] += t
        m["count"] += 1

    def finish(items, n=None):
        out = sorted(items, key=lambda x: -x["total"])
        out = out[:n] if n else out
        for x in out:
            x["total"] = _r(x["total"])
        return out

    total = sum(i.total or 0 for i in rows)
    return {
        "currency": cur,
        "currencies": {c: _r(by_currency[c]) for c in currencies},
        "total": _r(total),
        "tax": _r(tax),
        "count": len(rows),
        "average": _r(total / len(rows)) if rows else 0.0,
        "auto_approved": sum(1 for i in rows if i.auto_approved),
        "by_vendor": finish(vendors.values(), top),
        "by_category": finish(cats.values(), top),
        "by_month": sorted(finish(months.values()), key=lambda x: x["month"]),
    }


@router.get("/activity")
def activity(limit: int = Query(100, ge=1, le=500), action: Optional[str] = None, actor: Optional[str] = None,
             db: Session = Depends(get_db), _: Principal = Depends(require("approver"))):
    """Everything that happened, newest first: uploads, edits, approvals, syncs, settings changes."""
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if actor:
        stmt = stmt.where(AuditLog.actor.ilike(f"%{actor}%"))
    logs = db.scalars(stmt).all()
    ids = {r.invoice_id for r in logs if r.invoice_id}
    names = {}
    if ids:
        for inv in db.scalars(select(Invoice).where(Invoice.id.in_(ids))).all():
            names[inv.id] = f"{inv.vendor_name or inv.file_name} {inv.invoice_number or ''}".strip()
    return [{"id": r.id, "invoice_id": r.invoice_id, "invoice": names.get(r.invoice_id), "actor": r.actor,
             "action": r.action, "details": r.details, "created_at": r.created_at} for r in logs]
