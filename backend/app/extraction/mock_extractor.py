"""Rule-based extractor used when no LLM key is configured (local demo + unit tests).
It only handles clean text PDFs; scans come back empty with low confidence so they go to review."""
from __future__ import annotations

import re

from dateutil import parser as dateparser

from ..schemas import ExtractedLineItem, ExtractionResult, FieldConfidence
from .document import PreparedDocument

AMOUNT = r"[-]?[\$€£]?\s?([0-9]{1,3}(?:[,][0-9]{3})*(?:\.[0-9]{2})|[0-9]+(?:\.[0-9]{2}))"


def _num(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return float(s.replace(",", "").replace("$", "").replace("€", "").replace("£", "").strip())
    except ValueError:
        return None


def _find(pattern: str, text: str) -> str | None:
    m = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
    return m.group(1).strip() if m else None


def _date(s: str | None) -> str | None:
    if not s:
        return None
    try:
        return dateparser.parse(s, fuzzy=True).date().isoformat()
    except (ValueError, OverflowError):
        return None


def extract(doc: PreparedDocument, hints: str | None = None) -> ExtractionResult:
    text = doc.text if doc.method == "text" else ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith("---")]

    # first line that is not a document title ("INVOICE", "Tax Invoice", "Receipt #12", ...)
    title = re.compile(r"^(tax\s+)?(invoice|receipt|bill|credit\s+note|statement)\b[\s#:.\-\w]*$", re.I)
    vendor = None
    for ln in lines[:6]:
        cand = re.split(r"\s{3,}", ln)[0].strip()
        if cand and not title.match(cand) and not re.search(r"\d{3,}", cand):
            vendor = cand
            break
    number = _find(r"(?:invoice|receipt|bill)\s*(?:no\.?|number|#)\s*[:#]?\s*([A-Z0-9][A-Z0-9\-/]*)", text)
    inv_date = _date(_find(r"(?:invoice\s*date|date\s*issued|issue\s*date|^date)\s*[:\-]?\s*([A-Za-z0-9 ,./\-]{6,20})", text))
    due = _date(_find(r"(?:due\s*date|payment\s*due)\s*[:\-]?\s*([A-Za-z0-9 ,./\-]{6,20})", text))
    subtotal = _num(_find(r"sub\s*-?total\s*[:\-]?\s*" + AMOUNT, text))
    tax = _num(_find(r"(?:tax|vat|gst)[^\n0-9$€£]*" + AMOUNT, text))
    total = _num(_find(r"(?:total\s*due|amount\s*due|balance\s*due|grand\s*total|^\s*total)\s*[:\-]?\s*[A-Z]{0,3}\s*" + AMOUNT, text))
    po = _find(r"(?:P\.?O\.?\s*(?:number|no\.?|#)?|purchase\s*order)\s*[:#]?\s*([A-Z0-9\-]{3,})", text)
    currency = "EUR" if "€" in text else "GBP" if "£" in text else ("USD" if "$" in text or text else None)
    m = re.search(r"\b(USD|EUR|GBP|CAD|AUD|PKR|INR|AED)\b", text)
    if m:
        currency = m.group(1)

    items: list[ExtractedLineItem] = []
    row = re.compile(r"^(.{3,}?)\s{2,}([0-9]+(?:\.[0-9]+)?)\s{2,}" + AMOUNT + r"\s{2,}" + AMOUNT + r"\s*$")
    for ln in lines:
        mm = row.match(ln)
        if mm:
            items.append(ExtractedLineItem(description=mm.group(1).strip(), quantity=float(mm.group(2)),
                                           unit_price=_num(mm.group(3)), amount=_num(mm.group(4)) or 0.0))

    if subtotal is None and items:
        subtotal = round(sum(i.amount for i in items), 2)
    if total is None and subtotal is not None:
        total = round(subtotal + (tax or 0), 2)

    def c(v, good=0.9):
        return good if v not in (None, [], "") else 0.3

    return ExtractionResult(
        document_type="invoice" if text else "other",
        vendor_name=vendor, vendor_address=None, vendor_tax_id=None,
        invoice_number=number, invoice_date=inv_date, due_date=due, currency=currency,
        subtotal=subtotal, tax=tax if tax is not None else (0.0 if total is not None else None), total=total,
        po_number=po, payment_terms=_find(r"(net\s*\d+)", text), line_items=items,
        confidence=FieldConfidence(
            document_type=0.9 if text else 0.2, vendor_name=c(vendor, 0.85), invoice_number=c(number),
            invoice_date=c(inv_date), due_date=c(due, 0.85), currency=c(currency, 0.85), subtotal=c(subtotal),
            tax=c(tax), total=c(total), po_number=0.9 if po else 0.8, line_items=c(items, 0.85),
        ),
        notes=None if text else "Mock extractor cannot read images; configure an LLM provider.",
    )
