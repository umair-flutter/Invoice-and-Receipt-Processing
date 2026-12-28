"""Vendor resolution and vendor -> expense-category learning."""
from __future__ import annotations

from typing import Optional

from rapidfuzz import fuzz, process
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import Invoice, Vendor
from ..validation import normalize_vendor

FUZZY_MATCH = 90  # token-set ratio needed to treat two names as the same vendor


def find_vendor(db: Session, name: Optional[str]) -> Optional[Vendor]:
    norm = normalize_vendor(name)
    if not norm:
        return None
    exact = db.scalar(select(Vendor).where(Vendor.normalized_name == norm))
    if exact:
        return exact
    vendors = db.scalars(select(Vendor)).all()
    choices: dict[str, Vendor] = {}
    for v in vendors:
        choices[v.normalized_name] = v
        for alias in v.aliases or []:
            choices[normalize_vendor(alias)] = v
    if not choices:
        return None
    best = process.extractOne(norm, list(choices.keys()), scorer=fuzz.token_set_ratio)
    if best and best[1] >= FUZZY_MATCH:
        return choices[best[0]]
    return None


def resolve_vendor(db: Session, name: Optional[str], tax_id: Optional[str] = None) -> Optional[Vendor]:
    """Find an existing vendor (exact, alias or fuzzy) or create a new one."""
    if not name:
        return None
    vendor = find_vendor(db, name)
    if vendor is None:
        vendor = Vendor(name=name.strip(), normalized_name=normalize_vendor(name), tax_id=tax_id, aliases=[])
        db.add(vendor)
        db.flush()
    elif name.strip() != vendor.name and name.strip() not in (vendor.aliases or []):
        vendor.aliases = [*(vendor.aliases or []), name.strip()]
    if tax_id and not vendor.tax_id:
        vendor.tax_id = tax_id
    return vendor


def hints_for_text(db: Session, text: str) -> Optional[str]:
    """Before extraction, look for a known vendor name in the text and return its learned hints."""
    if not text:
        return None
    low = text.lower()
    for v in db.scalars(select(Vendor).where(Vendor.extraction_hints.is_not(None))).all():
        names = [v.name, *(v.aliases or [])]
        if any(n and n.lower() in low for n in names):
            return v.extraction_hints
    return None


def suggest_category(vendor: Optional[Vendor]) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Return (category_id, category_name, source) for a vendor."""
    if vendor is None:
        return None, None, None
    if vendor.default_category:
        return vendor.default_category, vendor.default_category_name, "vendor_default"
    stats = vendor.category_stats or {}
    if stats:
        cat_id, info = max(stats.items(), key=lambda kv: kv[1].get("count", 0))
        return cat_id, info.get("name"), "learned"
    return None, None, None


def learn_from_approval(db: Session, inv: Invoice) -> None:
    """Called when a bill is approved: remember which category was used for this vendor."""
    if not inv.vendor_id or not inv.category:
        return
    vendor = db.get(Vendor, inv.vendor_id)
    if vendor is None:
        return
    stats = dict(vendor.category_stats or {})
    entry = dict(stats.get(inv.category, {"name": inv.category_name, "count": 0}))
    entry["count"] = entry.get("count", 0) + 1
    entry["name"] = inv.category_name or entry.get("name")
    stats[inv.category] = entry
    vendor.category_stats = stats
    vendor.invoice_count = (vendor.invoice_count or 0) + 1


def learn_from_corrections(db: Session, inv: Invoice, changed: dict) -> None:
    """Turn reviewer corrections into short hints that are fed to the model next time
    a document from this vendor arrives (e.g. 'dates are DD/MM/YYYY')."""
    if not inv.vendor_id or not changed:
        return
    vendor = db.get(Vendor, inv.vendor_id)
    if vendor is None:
        return
    notes = []
    for field, (old, new) in changed.items():
        if field in ("invoice_date", "due_date") and old and new:
            o, n = str(old), str(new)
            if o[5:7] == n[8:10] and o[8:10] == n[5:7]:
                notes.append("Dates on this vendor's invoices are written day-first (DD/MM/YYYY).")
        elif field == "invoice_number" and old and new:
            notes.append(f"The invoice number looks like '{new}' (not '{old}').")
        elif field == "tax" and new is not None:
            notes.append("Check the tax line carefully; it was corrected by a reviewer before.")
    if not notes:
        return
    existing = (vendor.extraction_hints or "").splitlines()
    merged = list(dict.fromkeys([*existing, *notes]))[-8:]  # keep the last 8 unique hints
    vendor.extraction_hints = "\n".join(h for h in merged if h)
