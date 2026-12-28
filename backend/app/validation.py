"""Validation rules. Any issue with severity "error" sends an invoice to NEEDS_REVIEW."""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Invoice, Status, get_runtime

ISO_CURRENCIES = {
    "USD", "EUR", "GBP", "CAD", "AUD", "NZD", "JPY", "CNY", "INR", "PKR", "AED", "SAR", "QAR", "CHF", "SEK",
    "NOK", "DKK", "PLN", "CZK", "HUF", "ZAR", "BRL", "MXN", "SGD", "HKD", "KRW", "TRY", "ILS", "EGP", "NGN",
    "KES", "MYR", "THB", "IDR", "PHP", "VND", "BDT", "LKR", "KWD", "BHD", "OMR", "RON", "BGN", "CLP", "COP", "ARS",
}
_SUFFIXES = r"\b(incorporated|inc|llc|l\.l\.c|ltd|limited|co|corp|corporation|company|gmbh|ag|sa|srl|bv|plc|pvt|pty|private)\b"


def normalize_vendor(name: Optional[str]) -> str:
    if not name:
        return ""
    s = name.lower().replace("&", " and ")
    s = re.sub(_SUFFIXES, " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def normalize_invoice_number(num: Optional[str]) -> str:
    if not num:
        return ""
    s = re.sub(r"[^A-Za-z0-9]", "", num).upper()
    s = re.sub(r"^(NO|NUMBER)", "", s)
    return s.lstrip("0") or s


def issue(code: str, severity: str, message: str, field: Optional[str] = None, ref: Optional[str] = None) -> dict:
    return {"code": code, "severity": severity, "field": field, "message": message, "ref": ref}


def _close(a: float, b: float, tol: float) -> bool:
    return abs(round(a - b, 4)) <= tol + 1e-9


def check_amounts(subtotal, tax, total, line_items: Sequence, tol: float) -> list[dict]:
    out: list[dict] = []
    amounts = [li.amount if hasattr(li, "amount") else li["amount"] for li in line_items]
    if line_items and subtotal is not None:
        s = round(sum(a or 0 for a in amounts), 2)
        if not _close(s, subtotal, tol):
            # Some invoices list tax-inclusive lines: accept if the lines add up to the total instead.
            if total is not None and _close(s, total, tol):
                out.append(issue("lines_include_tax", "info",
                                 f"Line items ({s:.2f}) add up to the total, so they appear to include tax.", "line_items"))
            else:
                out.append(issue("line_sum_mismatch", "error",
                                 f"Line items add up to {s:.2f} but subtotal is {subtotal:.2f} "
                                 f"(difference {s - subtotal:+.2f}).", "subtotal"))
    elif not line_items:
        out.append(issue("no_line_items", "warning", "No line items were found.", "line_items"))

    if total is not None:
        if subtotal is not None:
            expected = round(subtotal + (tax or 0), 2)
            if not _close(expected, total, tol):
                out.append(issue("total_mismatch", "error",
                                 f"Subtotal {subtotal:.2f} + tax {(tax or 0):.2f} = {expected:.2f}, "
                                 f"but total is {total:.2f}.", "total"))
        if subtotal and tax and subtotal > 0 and tax / subtotal > 0.30:
            out.append(issue("tax_rate_high", "warning",
                             f"Tax is {tax / subtotal:.0%} of the subtotal, which is unusually high.", "tax"))
        if total == 0:
            out.append(issue("zero_total", "warning", "The total is zero.", "total"))

    for i, li in enumerate(line_items):
        q = li.quantity if hasattr(li, "quantity") else li.get("quantity")
        p = li.unit_price if hasattr(li, "unit_price") else li.get("unit_price")
        a = li.amount if hasattr(li, "amount") else li.get("amount")
        if q is not None and p is not None and a is not None and not _close(round(q * p, 2), a, max(tol, 0.011)):
            out.append(issue("line_math", "warning",
                             f"Line {i + 1}: {q} x {p:.2f} = {q * p:.2f}, but amount is {a:.2f}.", "line_items"))
    return out


def check_fields(inv, today: Optional[date] = None) -> list[dict]:
    today = today or date.today()
    out: list[dict] = []
    if inv.document_type in ("other", "statement"):
        out.append(issue("not_an_invoice", "error",
                         f"This looks like a {inv.document_type}, not an invoice or receipt.", "document_type"))
    if not inv.vendor_name:
        out.append(issue("missing_vendor", "error", "Vendor name is missing.", "vendor_name"))
    if not inv.invoice_number:
        sev = "warning" if inv.document_type == "receipt" else "error"
        out.append(issue("missing_invoice_number", sev, "Invoice number is missing.", "invoice_number"))
    if not inv.invoice_date:
        out.append(issue("missing_date", "error", "Invoice date is missing.", "invoice_date"))
    if inv.total is None:
        out.append(issue("missing_total", "error", "Total amount is missing.", "total"))
    if inv.invoice_date:
        if inv.invoice_date > today + timedelta(days=2):
            out.append(issue("future_date", "warning", "Invoice date is in the future.", "invoice_date"))
        if inv.invoice_date < today - timedelta(days=365):
            out.append(issue("old_invoice", "warning", "Invoice is more than a year old.", "invoice_date"))
    if inv.invoice_date and inv.due_date and inv.due_date < inv.invoice_date:
        out.append(issue("due_before_invoice", "error", "Due date is before the invoice date.", "due_date"))
    if inv.due_date and inv.due_date < today and inv.document_type != "receipt":
        out.append(issue("overdue", "info", f"Already overdue (due {inv.due_date.isoformat()}).", "due_date"))
    if inv.currency and inv.currency.upper() not in ISO_CURRENCIES:
        out.append(issue("bad_currency", "warning", f"'{inv.currency}' is not a recognised currency code.", "currency"))
    if not inv.currency:
        out.append(issue("missing_currency", "warning", "Currency is missing.", "currency"))
    if inv.total is not None and inv.total < 0 and inv.document_type != "credit_note":
        out.append(issue("negative_total", "warning", "Negative total on a document that is not a credit note.", "total"))
    return out


def check_confidence(confidence: dict, threshold: float) -> list[dict]:
    low = [f for f, c in (confidence or {}).items() if isinstance(c, (int, float)) and c < threshold]
    if not low:
        return []
    return [issue("low_confidence", "warning", f"Low confidence: {', '.join(sorted(low))}.", None)]


def find_duplicate(db: Session, inv: Invoice) -> Optional[Invoice]:
    if not inv.invoice_number_normalized or not inv.vendor_name:
        return None
    vnorm = normalize_vendor(inv.vendor_name)
    rows = db.scalars(
        select(Invoice).where(
            Invoice.invoice_number_normalized == inv.invoice_number_normalized,
            Invoice.id != inv.id,
            Invoice.status.notin_([Status.REJECTED, Status.ERROR]),
        )
    ).all()
    for other in rows:
        if normalize_vendor(other.vendor_name) == vnorm:
            return other
    return None


def find_possible_duplicate(db: Session, inv: Invoice) -> Optional[Invoice]:
    """Same vendor, same total, same date but a different number: often a re-sent invoice."""
    if inv.total is None or not inv.invoice_date or not inv.vendor_name:
        return None
    rows = db.scalars(
        select(Invoice).where(
            Invoice.total == inv.total,
            Invoice.invoice_date == inv.invoice_date,
            Invoice.id != inv.id,
            Invoice.status.notin_([Status.REJECTED, Status.ERROR]),
        )
    ).all()
    vnorm = normalize_vendor(inv.vendor_name)
    return next((o for o in rows if normalize_vendor(o.vendor_name) == vnorm), None)


def validate_invoice(db: Session, inv: Invoice, extra: Optional[list[dict]] = None) -> list[dict]:
    tol = float(get_runtime(db, "amount_tolerance"))
    threshold = float(get_runtime(db, "low_confidence_threshold"))
    inv.invoice_number_normalized = normalize_invoice_number(inv.invoice_number) or None

    issues = check_fields(inv)
    issues += check_amounts(inv.subtotal, inv.tax, inv.total, inv.line_items, tol)
    issues += check_confidence(inv.confidence, threshold)

    dup = find_duplicate(db, inv)
    if dup:
        issues.append(issue("duplicate", "error",
                            f"Duplicate of invoice {dup.invoice_number} from {dup.vendor_name} "
                            f"(status {dup.status}).", "invoice_number", ref=dup.id))
    else:
        maybe = find_possible_duplicate(db, inv)
        if maybe:
            issues.append(issue("possible_duplicate", "warning",
                                f"Same vendor, date and total as invoice {maybe.invoice_number}.", None, ref=maybe.id))
    issues += extra or []
    return issues


def has_errors(issues: list[dict]) -> bool:
    return any(i["severity"] == "error" for i in issues)


def duplicate_of(issues: list[dict]) -> Optional[str]:
    for i in issues:
        if i["code"] in ("duplicate", "possible_duplicate") and i.get("ref"):
            return i["ref"]
    return None
