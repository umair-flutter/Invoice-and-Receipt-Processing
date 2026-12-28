"""End-to-end processing: store file -> extract -> validate -> route (review / ready / auto-approve) -> sync."""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import date, datetime
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import Invoice, LineItem, SessionLocal, Status, audit, get_runtime, utcnow
from .extraction import document
from .extraction.claude_extractor import ExtractionError
from .schemas import ExtractionResult
from .services import anomaly, approvals, notifications, po_matching, vendors
from .storage import get_storage
from .validation import has_errors, validate_invoice

log = logging.getLogger("invoiceflow.pipeline")
settings = get_settings()


class DuplicateFileError(HTTPException):
    def __init__(self, existing: Invoice):
        super().__init__(409, {"message": "This file was already uploaded.", "invoice_id": existing.id,
                               "status": existing.status})


def _extractor():
    provider = settings.llm_provider
    if provider == "anthropic" and not settings.anthropic_api_key:
        provider = "mock"
    if provider == "openai" and not settings.openai_api_key:
        provider = "mock"
    if provider == "anthropic":
        from .extraction import claude_extractor as mod
    elif provider == "openai":
        from .extraction import openai_extractor as mod
    else:
        from .extraction import mock_extractor as mod
    return provider, mod.extract


def _parse_date(s: Optional[str]) -> Optional[date]:
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name)[-120:] or "file"


# ---------------------------------------------------------------------------
def ingest(db: Session, data: bytes, filename: str, declared_mime: Optional[str], source: str = "upload",
           source_email: Optional[str] = None, source_subject: Optional[str] = None,
           actor: str = "system") -> Invoice:
    """Store a new file and create the invoice row (status NEW). Blocks exact re-uploads."""
    if not data:
        raise HTTPException(400, "Empty file")
    if len(data) > document.MAX_FILE_BYTES:
        raise HTTPException(413, "File is larger than 20 MB")
    mime = document.sniff_mime(data, declared_mime, filename)
    if mime not in document.ALLOWED_MIMES:
        raise HTTPException(415, f"Unsupported file type for {filename}. Upload a PDF or an image.")

    file_hash = hashlib.sha256(data).hexdigest()
    existing = db.scalar(select(Invoice).where(Invoice.file_hash == file_hash,
                                               Invoice.status != Status.REJECTED))
    if existing:
        raise DuplicateFileError(existing)

    inv = Invoice(source=source, source_email=source_email, source_subject=source_subject,
                  file_name=filename, file_mime=mime, file_hash=file_hash, file_path="", status=Status.NEW)
    db.add(inv)
    db.flush()
    inv.file_path = f"{utcnow():%Y/%m}/{inv.id}/{_safe_name(filename)}"
    get_storage().save(inv.file_path, data, mime)
    audit(db, "uploaded", inv.id, actor, source=source, file=filename, sender=source_email)
    db.commit()
    return inv


def apply_extraction(db: Session, inv: Invoice, result: ExtractionResult) -> None:
    inv.document_type = result.document_type
    inv.vendor_name = result.vendor_name
    inv.vendor_address = result.vendor_address
    inv.vendor_tax_id = result.vendor_tax_id
    inv.invoice_number = result.invoice_number
    inv.invoice_date = _parse_date(result.invoice_date)
    inv.due_date = _parse_date(result.due_date)
    inv.currency = (result.currency or settings.default_currency).upper()[:3]
    inv.subtotal = result.subtotal
    inv.tax = result.tax
    inv.total = result.total
    inv.po_number = result.po_number
    inv.payment_terms = result.payment_terms
    inv.notes = result.notes
    inv.confidence = {k: max(0.0, min(1.0, float(v))) for k, v in result.confidence.model_dump().items()}
    inv.raw_extraction = result.model_dump()
    inv.line_items = [
        LineItem(position=i, description=li.description, quantity=li.quantity,
                 unit_price=li.unit_price, amount=li.amount)
        for i, li in enumerate(result.line_items)
    ]
    # date sanity the model sometimes misses: compute due date from "Net N" terms
    if inv.due_date is None and inv.invoice_date and inv.payment_terms:
        m = re.search(r"net\s*(\d{1,3})", inv.payment_terms, re.I)
        if m:
            from datetime import timedelta
            inv.due_date = inv.invoice_date + timedelta(days=int(m.group(1)))


def revalidate(db: Session, inv: Invoice) -> list[dict]:
    """Vendor match, category suggestion, PO match and all validation rules."""
    vendor = vendors.resolve_vendor(db, inv.vendor_name, inv.vendor_tax_id)
    inv.vendor_id = vendor.id if vendor else None
    if not inv.category:
        cat, name, src = vendors.suggest_category(vendor)
        inv.category, inv.category_name, inv.category_source = cat, name, src
    po, po_issues = po_matching.match_po(db, inv)
    inv.purchase_order_id = po.id if po else None
    issues = validate_invoice(db, inv, extra=po_issues + anomaly.check(db, inv))
    inv.validation = issues
    inv.required_approval_levels = max(1, len(approvals.required_levels(db, inv)))
    return issues


def min_confidence(inv: Invoice) -> float:
    vals = [v for v in (inv.confidence or {}).values() if isinstance(v, (int, float))]
    return min(vals) if vals else 0.0


def route(db: Session, inv: Invoice) -> None:
    """Decide the status after validation and apply auto-approval when allowed."""
    issues = inv.validation or []
    if has_errors(issues):
        inv.status = Status.NEEDS_REVIEW
        return
    conf = min_confidence(inv)
    threshold = float(get_runtime(db, "low_confidence_threshold"))
    inv.status = Status.READY if conf >= threshold else Status.NEEDS_REVIEW

    can_auto = (
        bool(get_runtime(db, "auto_approve_enabled"))
        and inv.status == Status.READY
        and conf >= float(get_runtime(db, "auto_approve_min_confidence"))
        and inv.total is not None
        and abs(inv.total) <= float(get_runtime(db, "auto_approve_max_total"))
        and not any(i["severity"] == "warning" for i in issues)
        and len(approvals.required_levels(db, inv)) == 0  # amount-based chain always needs humans
        and inv.document_type in ("invoice", "receipt")
    )
    if can_auto:
        mark_approved(db, inv, "auto-approval", auto=True)


def mark_approved(db: Session, inv: Invoice, actor: str, auto: bool = False) -> None:
    inv.status = Status.APPROVED
    inv.approved_by = actor
    inv.approved_at = utcnow()
    inv.auto_approved = auto
    vendors.learn_from_approval(db, inv)
    po_matching.apply_billing(db, inv)
    audit(db, "auto_approved" if auto else "approved", inv.id, actor)


def process(invoice_id: str, sync: Optional[bool] = None) -> None:
    """Runs in a background task (own DB session)."""
    db = SessionLocal()
    try:
        inv = db.get(Invoice, invoice_id)
        if inv is None:
            return
        process_invoice(db, inv, sync=sync)
    finally:
        db.close()


def process_invoice(db: Session, inv: Invoice, sync: Optional[bool] = None) -> Invoice:
    inv.status = Status.PROCESSING
    inv.error = None
    db.commit()
    provider, extract = _extractor()
    try:
        data = get_storage().load(inv.file_path)
        prepared = document.prepare(data, inv.file_mime)
        inv.page_count = prepared.page_count
        inv.extraction_method = "mock" if provider == "mock" else prepared.method
        hints = vendors.hints_for_text(db, prepared.text) if prepared.text else None
        result = extract(prepared, hints)
        apply_extraction(db, inv, result)
        revalidate(db, inv)
        route(db, inv)
        audit(db, "extracted", inv.id, provider=provider, method=inv.extraction_method,
              status=inv.status, min_confidence=round(min_confidence(inv), 3))
        db.commit()
    except (ExtractionError, ValueError) as exc:
        db.rollback()
        inv = db.get(Invoice, inv.id)
        inv.status = Status.ERROR
        inv.error = str(exc)
        audit(db, "extraction_failed", inv.id, error=str(exc))
        db.commit()
        notifications.notify(f"Invoice extraction failed for {inv.file_name}: {exc}")
        return inv
    except Exception as exc:  # never leave an invoice stuck in PROCESSING
        log.exception("processing failed")
        db.rollback()
        inv = db.get(Invoice, inv.id)
        inv.status = Status.ERROR
        inv.error = f"Unexpected error: {exc}"
        db.commit()
        return inv

    if inv.status == Status.NEEDS_REVIEW:
        notifications.notify(
            f"Invoice needs review: {inv.vendor_name or inv.file_name} {inv.invoice_number or ''} "
            f"{inv.currency or ''} {inv.total if inv.total is not None else ''}\n"
            f"{settings.frontend_url}/invoices/{inv.id}"
        )
    do_sync = bool(get_runtime(db, "auto_sync_on_approve")) if sync is None else sync
    if inv.status == Status.APPROVED and do_sync:
        from .integrations.sync import sync_invoice
        sync_invoice(db, inv)
    return inv


def stuck_invoice_ids(db: Session) -> list[str]:
    """Invoices left in NEW/PROCESSING by a restart or crash (the background task was lost)."""
    return list(db.scalars(select(Invoice.id).where(Invoice.status.in_([Status.NEW, Status.PROCESSING]))).all())


def recover_stuck() -> int:
    db = SessionLocal()
    try:
        ids = stuck_invoice_ids(db)
    finally:
        db.close()
    for invoice_id in ids:
        log.info("re-processing invoice %s left unfinished by a restart", invoice_id)
        process(invoice_id)
    return len(ids)
