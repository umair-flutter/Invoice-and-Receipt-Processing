"""Fraud / anomaly checks based on a vendor's history.

- amount_anomaly: the total is far above what this vendor usually bills (typo, inflated or fake invoice).
- new_vendor: first invoice from this vendor (a common fraud pattern is a lookalike vendor).
"""
from __future__ import annotations

from statistics import median
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import Invoice, Status, get_runtime
from ..validation import issue


def vendor_totals(db: Session, vendor_id: str, exclude_id: Optional[str] = None) -> list[float]:
    rows = db.scalars(
        select(Invoice.total).where(
            Invoice.vendor_id == vendor_id,
            Invoice.status.in_([Status.APPROVED, Status.SYNCED]),
            Invoice.total.is_not(None),
            Invoice.total > 0,
            Invoice.id != (exclude_id or ""),
        )
    ).all()
    return [float(t) for t in rows]


def check(db: Session, inv: Invoice) -> list[dict]:
    if inv.total is None or inv.total <= 0 or inv.document_type == "credit_note":
        return []
    if not inv.vendor_id:
        if inv.vendor_name:
            return [issue("new_vendor", "info", "First invoice from this vendor: check it is a real supplier.",
                          "vendor_name")]
        return []
    history = vendor_totals(db, inv.vendor_id, inv.id)
    if not history:
        return [issue("new_vendor", "info", "First invoice from this vendor: check it is a real supplier.",
                      "vendor_name")]
    if len(history) < get_settings().anomaly_min_history:
        return []
    med = median(history)
    factor = float(get_runtime(db, "anomaly_factor"))
    if med > 0 and inv.total > med * factor:
        return [issue("amount_anomaly", "warning",
                      f"Total {inv.total:,.2f} is {inv.total / med:.1f}x this vendor's usual amount "
                      f"(median {med:,.2f} over {len(history)} invoices).", "total")]
    return []
