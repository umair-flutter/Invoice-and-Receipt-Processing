"""Purchase-order matching (2-way: PO vs invoice)."""
from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import Invoice, PurchaseOrder, get_runtime
from ..validation import issue, normalize_vendor


def _norm_po(po: Optional[str]) -> str:
    return "".join(ch for ch in (po or "").upper() if ch.isalnum())


def match_po(db: Session, inv: Invoice) -> tuple[Optional[PurchaseOrder], list[dict]]:
    tol_pct = float(get_runtime(db, "po_match_tolerance_pct"))
    open_pos = db.scalars(select(PurchaseOrder).where(PurchaseOrder.status != "closed")).all()
    if not open_pos:
        return None, []

    po: Optional[PurchaseOrder] = None
    if inv.po_number:
        target = _norm_po(inv.po_number)
        po = next((p for p in open_pos if _norm_po(p.po_number) == target), None)
        if po is None:
            return None, [issue("po_not_found", "warning",
                                f"PO {inv.po_number} is on the invoice but no open PO has that number.", "po_number")]
    elif inv.vendor_name and inv.total is not None:
        vnorm = normalize_vendor(inv.vendor_name)
        candidates = [p for p in open_pos if normalize_vendor(p.vendor_name) == vnorm]
        for p in candidates:
            remaining = p.total - (p.billed_amount or 0)
            if remaining > 0 and abs(inv.total - remaining) <= remaining * tol_pct / 100:
                po = p
                break
        if po is None:
            return None, []

    issues: list[dict] = []
    if normalize_vendor(po.vendor_name) != normalize_vendor(inv.vendor_name):
        issues.append(issue("po_vendor_mismatch", "error",
                            f"PO {po.po_number} belongs to {po.vendor_name}, not {inv.vendor_name}.", "vendor_name"))
    remaining = po.total - (po.billed_amount or 0)
    if inv.total is not None and inv.total > remaining * (1 + tol_pct / 100) + 0.01:
        issues.append(issue("po_over_billed", "error",
                            f"Invoice total {inv.total:.2f} exceeds the remaining PO amount {remaining:.2f} "
                            f"on PO {po.po_number}.", "total"))
    if inv.currency and po.currency and inv.currency.upper() != po.currency.upper():
        issues.append(issue("po_currency_mismatch", "warning",
                            f"PO is in {po.currency}, invoice is in {inv.currency}.", "currency"))
    if not issues:
        issues.append(issue("po_matched", "info", f"Matched to PO {po.po_number}.", "po_number", ref=po.id))
    return po, issues


def apply_billing(db: Session, inv: Invoice) -> None:
    """When an invoice is approved, count its total against the PO."""
    if not inv.purchase_order_id or inv.total is None:
        return
    po = db.get(PurchaseOrder, inv.purchase_order_id)
    if po is None:
        return
    po.billed_amount = round((po.billed_amount or 0) + inv.total, 2)
    po.status = "closed" if po.billed_amount >= po.total - 0.01 else "matched"
