from __future__ import annotations

import csv
import re
import io
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..config import get_settings
from ..db import AuditLog, Invoice, LineItem, Status, audit, get_db, get_runtime
from ..integrations.oauth import IntegrationError
from ..integrations.sync import sync_invoice
from ..pipeline import DuplicateFileError, ingest, mark_approved, process, process_invoice, revalidate
from ..schemas import (ApproveRequest, BulkAction, CommentIn, CommentOut, InvoiceDetail, InvoiceUpdate,
                       RejectRequest)
from ..security import Principal, create_token, file_token_principal, get_principal, require
from ..services import approvals, vendors
from ..services.notifications import notify
from ..storage import get_storage
from ..validation import has_errors
from .serializers import detail, summary

router = APIRouter(prefix="/invoices", tags=["invoices"])


def _get(db: Session, invoice_id: str) -> Invoice:
    inv = db.scalar(select(Invoice).where(Invoice.id == invoice_id)
                    .options(selectinload(Invoice.line_items), selectinload(Invoice.approvals),
                             selectinload(Invoice.comments)))
    if inv is None:
        raise HTTPException(404, "Invoice not found")
    return inv


def _filtered(status: Optional[str], q: Optional[str], date_from: Optional[date], date_to: Optional[date],
              due: Optional[str], source: Optional[str]):
    stmt = select(Invoice)
    if status:
        stmt = stmt.where(Invoice.status.in_([s.strip().upper() for s in status.split(",")]))
    if source:
        stmt = stmt.where(Invoice.source == source)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Invoice.vendor_name.ilike(like), Invoice.invoice_number.ilike(like),
                              Invoice.file_name.ilike(like), Invoice.po_number.ilike(like)))
    if date_from:
        stmt = stmt.where(Invoice.invoice_date >= date_from)
    if date_to:
        stmt = stmt.where(Invoice.invoice_date <= date_to)
    if due == "soon":
        stmt = stmt.where(Invoice.payment_status == "unpaid", Invoice.due_date.is_not(None),
                          Invoice.due_date <= date.today() + timedelta(days=7),
                          Invoice.status.in_([Status.APPROVED, Status.SYNCED]))
    elif due == "overdue":
        stmt = stmt.where(Invoice.payment_status == "unpaid", Invoice.due_date < date.today(),
                          Invoice.status.in_([Status.APPROVED, Status.SYNCED]))
    return stmt


# --- upload -----------------------------------------------------------------
@router.post("/upload")
async def upload(background: BackgroundTasks, files: list[UploadFile] = File(...),
                 db: Session = Depends(get_db), p: Principal = Depends(require("reviewer"))):
    results = []
    for f in files:
        data = await f.read()
        try:
            inv = ingest(db, data, f.filename or "upload", f.content_type, source="upload", actor=p.email)
            if get_settings().serverless:
                process_invoice(db, inv)  # no background work after the response on serverless
            else:
                background.add_task(process, inv.id)
            results.append({"file": f.filename, "id": inv.id, "status": inv.status})
        except DuplicateFileError as exc:
            results.append({"file": f.filename, "duplicate": True, **exc.detail})
        except HTTPException as exc:
            results.append({"file": f.filename, "error": exc.detail})
    return {"results": results}


# --- list / stats / export ---------------------------------------------------
@router.get("")
def list_invoices(status: Optional[str] = None, q: Optional[str] = None, date_from: Optional[date] = None,
                  date_to: Optional[date] = None, due: Optional[str] = None, source: Optional[str] = None,
                  page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                  sort: str = "-created_at", db: Session = Depends(get_db), _: Principal = Depends(get_principal)):
    stmt = _filtered(status, q, date_from, date_to, due, source)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    col_name = sort.lstrip("-")
    col = getattr(Invoice, col_name, Invoice.created_at) if col_name in {
        "created_at", "invoice_date", "due_date", "total", "vendor_name", "status"} else Invoice.created_at
    stmt = stmt.order_by(col.desc() if sort.startswith("-") else col.asc())
    rows = db.scalars(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [summary(r) for r in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/stats")
def stats(db: Session = Depends(get_db), _: Principal = Depends(get_principal)):
    counts = dict(db.execute(select(Invoice.status, func.count()).group_by(Invoice.status)).all())
    today = date.today()
    open_q = select(Invoice).where(Invoice.payment_status == "unpaid",
                                   Invoice.status.in_([Status.APPROVED, Status.SYNCED]))
    unpaid = db.scalars(open_q).all()
    month_start = today.replace(day=1)
    this_month = db.scalars(select(Invoice).where(Invoice.created_at >= month_start)).all()
    auto = sum(1 for i in this_month if i.auto_approved)
    approved_month = sum(1 for i in this_month if i.status in (Status.APPROVED, Status.SYNCED))
    return {
        "by_status": {s: counts.get(s, 0) for s in Status.ALL},
        "to_review": counts.get(Status.NEEDS_REVIEW, 0) + counts.get(Status.READY, 0)
        + counts.get(Status.PENDING_APPROVAL, 0),
        "failed": counts.get(Status.FAILED, 0) + counts.get(Status.ERROR, 0),
        "unpaid_count": len(unpaid),
        "unpaid_by_currency": _sum_by_currency(unpaid),
        "overdue_count": sum(1 for i in unpaid if i.due_date and i.due_date < today),
        "due_7_days": sum(1 for i in unpaid if i.due_date and today <= i.due_date <= today + timedelta(days=7)),
        "processed_this_month": len(this_month),
        "auto_approval_rate": round(auto / approved_month, 3) if approved_month else 0.0,
    }


def _sum_by_currency(rows) -> dict:
    out: dict[str, float] = {}
    for r in rows:
        out[r.currency or "?"] = round(out.get(r.currency or "?", 0) + (r.total or 0), 2)
    return out


EXPORT_COLS = ["id", "status", "vendor_name", "invoice_number", "invoice_date", "due_date", "currency",
               "subtotal", "tax", "total", "po_number", "category_name", "payment_status", "source",
               "source_email", "external_provider", "external_id", "approved_by", "approved_at", "file_name"]


@router.get("/export")
def export(format: str = Query("csv", pattern="^(csv|xlsx)$"), status: Optional[str] = None,
           q: Optional[str] = None, date_from: Optional[date] = None, date_to: Optional[date] = None,
           due: Optional[str] = None, ids: Optional[str] = None,
           db: Session = Depends(get_db), _: Principal = Depends(get_principal)):
    stmt = _filtered(status, q, date_from, date_to, due, None).options(selectinload(Invoice.line_items))
    if ids:
        stmt = stmt.where(Invoice.id.in_(ids.split(",")))
    rows = db.scalars(stmt.order_by(Invoice.invoice_date.desc())).all()

    def val(inv, c):
        v = getattr(inv, c)
        return v.isoformat() if hasattr(v, "isoformat") else v

    stamp = date.today().isoformat()
    if format == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(EXPORT_COLS)
        for inv in rows:
            w.writerow([val(inv, c) for c in EXPORT_COLS])
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="invoices-{stamp}.csv"'})

    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Invoices"
    ws.append(EXPORT_COLS)
    for inv in rows:
        ws.append([val(inv, c) for c in EXPORT_COLS])
    ws2 = wb.create_sheet("Line items")
    ws2.append(["invoice_id", "vendor_name", "invoice_number", "position", "description",
                "quantity", "unit_price", "amount", "category"])
    for inv in rows:
        for li in inv.line_items:
            ws2.append([inv.id, inv.vendor_name, inv.invoice_number, li.position + 1, li.description,
                        li.quantity, li.unit_price, li.amount, li.category])
    for sheet in (ws, ws2):
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        sheet.freeze_panes = "A2"
        for col in sheet.columns:
            width = max(len(str(c.value or "")) for c in col[:200])
            sheet.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 50)
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return StreamingResponse(out, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="invoices-{stamp}.xlsx"'})


# --- bulk ----------------------------------------------------------------------
@router.post("/bulk")
def bulk(body: BulkAction, db: Session = Depends(get_db), p: Principal = Depends(require("reviewer"))):
    results = []
    for invoice_id in body.ids:
        try:
            if body.action == "approve":
                approve(invoice_id, ApproveRequest(), db, p)
            elif body.action == "reject":
                reject(invoice_id, RejectRequest(reason=body.reason or "Bulk rejected"), db, p)
            elif body.action == "sync":
                sync(invoice_id, db, p)
            elif body.action == "reprocess":
                reprocess(invoice_id, db, p)
            elif body.action == "mark_paid":
                mark_paid(invoice_id, db, p)
            elif body.action == "delete":
                if not p.has_role("admin"):
                    raise HTTPException(403, "Only admins can delete")
                delete(invoice_id, db, p)
            results.append({"id": invoice_id, "ok": True})
        except HTTPException as exc:
            db.rollback()
            results.append({"id": invoice_id, "ok": False, "error": exc.detail})
    return {"results": results}


# --- single invoice -----------------------------------------------------------
@router.get("/{invoice_id}", response_model=InvoiceDetail)
def get_invoice(invoice_id: str, db: Session = Depends(get_db), _: Principal = Depends(get_principal)):
    return detail(_get(db, invoice_id))


@router.get("/{invoice_id}/file-token")
def file_token(invoice_id: str, db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    _get(db, invoice_id)
    from ..db import User
    user = db.get(User, p.id)
    if user is None:
        raise HTTPException(403, "API keys cannot open files in the browser")
    return {"token": create_token(user, scope="file", minutes=30)}


@router.get("/{invoice_id}/file")
def get_file(invoice_id: str, db: Session = Depends(get_db), _: Principal = Depends(file_token_principal)):
    inv = _get(db, invoice_id)
    data = get_storage().load(inv.file_path)
    return Response(data, media_type=inv.file_mime,
                    headers={"Content-Disposition": f'inline; filename="{inv.file_name}"',
                             "Cache-Control": "private, max-age=600"})


@router.get("/{invoice_id}/audit")
def get_audit(invoice_id: str, db: Session = Depends(get_db), _: Principal = Depends(get_principal)):
    rows = db.scalars(select(AuditLog).where(AuditLog.invoice_id == invoice_id).order_by(AuditLog.created_at)).all()
    return [{"actor": r.actor, "action": r.action, "details": r.details, "created_at": r.created_at} for r in rows]


@router.get("/{invoice_id}/comments", response_model=list[CommentOut])
def list_comments(invoice_id: str, db: Session = Depends(get_db), _: Principal = Depends(get_principal)):
    return _get(db, invoice_id).comments


@router.post("/{invoice_id}/comments", response_model=CommentOut)
def add_comment(invoice_id: str, body: CommentIn, db: Session = Depends(get_db),
                p: Principal = Depends(require("viewer"))):
    from ..db import Comment
    inv = _get(db, invoice_id)
    c = Comment(invoice_id=inv.id, user_email=p.email, body=body.body.strip())
    db.add(c)
    audit(db, "commented", inv.id, p.email)
    db.commit()
    mentions = {m.lower() for m in re.findall(r"@([\w.+-]+@[\w-]+\.[\w.]+)", c.body)}
    if mentions:
        notify(f"{p.email} mentioned {', '.join(sorted(mentions))} on invoice "
               f"{inv.vendor_name or inv.file_name} #{inv.invoice_number or ''}: {c.body[:200]}")
    return c


@router.delete("/{invoice_id}/comments/{comment_id}")
def delete_comment(invoice_id: str, comment_id: str, db: Session = Depends(get_db),
                   p: Principal = Depends(get_principal)):
    from ..db import Comment
    c = db.get(Comment, comment_id)
    if c is None or c.invoice_id != invoice_id:
        raise HTTPException(404, "Comment not found")
    if c.user_email != p.email and not p.has_role("admin"):
        raise HTTPException(403, "You can only delete your own comments")
    db.delete(c)
    db.commit()
    return {"ok": True}


@router.patch("/{invoice_id}", response_model=InvoiceDetail)
def update_invoice(invoice_id: str, body: InvoiceUpdate, db: Session = Depends(get_db),
                   p: Principal = Depends(require("reviewer"))):
    inv = _get(db, invoice_id)
    if inv.status not in Status.EDITABLE:
        raise HTTPException(409, f"Invoice cannot be edited in status {inv.status}")
    changes = body.model_dump(exclude_unset=True)
    changed: dict = {}
    for field, value in changes.items():
        if field == "line_items":
            continue
        if field == "currency" and value:
            value = value.upper()[:3]
        old = getattr(inv, field)
        if old != value:
            changed[field] = (old, value)
            setattr(inv, field, value)
    if "category" in changed:
        inv.category_source = "manual"
    if body.line_items is not None:
        old_lines = [(li.description, li.quantity, li.unit_price, li.amount) for li in inv.line_items]
        new_lines = [(li.description, li.quantity, li.unit_price, li.amount) for li in body.line_items]
        if old_lines != new_lines or any(li.category for li in body.line_items):
            changed["line_items"] = (len(old_lines), len(new_lines))
            inv.line_items = [LineItem(position=i, description=li.description, quantity=li.quantity,
                                       unit_price=li.unit_price, amount=li.amount, category=li.category)
                              for i, li in enumerate(body.line_items)]
    if not changed:
        return detail(inv)

    # a human has now checked the corrected fields
    conf = dict(inv.confidence or {})
    for f in changed:
        if f in conf:
            conf[f] = 1.0
    inv.confidence = conf
    if "total" in changed and inv.approvals:
        inv.approvals.clear()  # amounts changed: earlier sign-offs no longer apply
    vendors.learn_from_corrections(db, inv, {k: v for k, v in changed.items() if k != "line_items"})
    if "vendor_name" in changed:
        inv.vendor_id = None
    revalidate(db, inv)
    if inv.status in (Status.ERROR, Status.FAILED) and inv.external_id is None:
        inv.error = None
    if inv.status != Status.FAILED:
        inv.status = Status.NEEDS_REVIEW if has_errors(inv.validation) else (
            Status.PENDING_APPROVAL if inv.approvals else Status.READY)
    audit(db, "edited", inv.id, p.email,
          changes={k: [str(o), str(n)] for k, (o, n) in changed.items()})
    db.commit()
    return detail(_get(db, invoice_id))


@router.post("/{invoice_id}/approve", response_model=InvoiceDetail)
def approve(invoice_id: str, body: ApproveRequest, db: Session = Depends(get_db),
            p: Principal = Depends(require("reviewer"))):
    inv = _get(db, invoice_id)
    if inv.status not in Status.APPROVABLE:
        raise HTTPException(409, f"Invoice cannot be approved in status {inv.status}")
    issues = revalidate(db, inv)
    errors = [i for i in issues if i["severity"] == "error"]
    if errors:
        only_dup = all(i["code"] == "duplicate" for i in errors)
        if not (only_dup and body.override_duplicate and p.has_role("admin")):
            db.commit()
            raise HTTPException(422, {"message": "Fix the validation errors before approving.", "issues": errors})
        audit(db, "duplicate_overridden", inv.id, p.email)

    rule = approvals.next_level(db, inv)
    ok, why = approvals.can_sign(p, rule, inv)
    if not ok:
        raise HTTPException(403, why)
    complete = approvals.sign(db, inv, p, body.comment)
    if complete:
        mark_approved(db, inv, p.email)
    else:
        inv.status = Status.PENDING_APPROVAL
        nxt = approvals.next_level(db, inv)
        audit(db, "approval_signed", inv.id, p.email, level=rule.level if rule else 1)
        notify(f"Invoice {inv.vendor_name} #{inv.invoice_number} ({inv.currency} {inv.total}) "
               f"needs level {nxt.level} approval ({nxt.name}).")
    db.commit()

    do_sync = bool(get_runtime(db, "auto_sync_on_approve")) if body.sync is None else body.sync
    if complete and do_sync and get_runtime(db, "accounting_provider") != "none":
        sync_invoice(db, inv, p.email)
    return detail(_get(db, invoice_id))


@router.post("/{invoice_id}/reject", response_model=InvoiceDetail)
def reject(invoice_id: str, body: RejectRequest, db: Session = Depends(get_db),
           p: Principal = Depends(require("reviewer"))):
    inv = _get(db, invoice_id)
    if inv.status in (Status.SYNCED, Status.REJECTED):
        raise HTTPException(409, f"Invoice cannot be rejected in status {inv.status}")
    from ..db import Approval
    db.add(Approval(invoice_id=inv.id, user_email=p.email, level=0, action="rejected", comment=body.reason))
    inv.status = Status.REJECTED
    inv.error = body.reason
    audit(db, "rejected", inv.id, p.email, reason=body.reason)
    db.commit()
    return detail(_get(db, invoice_id))


@router.post("/{invoice_id}/sync", response_model=InvoiceDetail)
def sync(invoice_id: str, db: Session = Depends(get_db), p: Principal = Depends(require("reviewer"))):
    inv = _get(db, invoice_id)
    try:
        sync_invoice(db, inv, p.email)
    except IntegrationError as exc:
        raise HTTPException(409, str(exc)) from exc
    return detail(_get(db, invoice_id))


@router.post("/{invoice_id}/reprocess", response_model=InvoiceDetail)
def reprocess(invoice_id: str, db: Session = Depends(get_db), p: Principal = Depends(require("reviewer"))):
    inv = _get(db, invoice_id)
    if inv.status in (Status.APPROVED, Status.SYNCED, Status.PROCESSING):
        raise HTTPException(409, f"Invoice cannot be reprocessed in status {inv.status}")
    inv.approvals.clear()
    inv.category = inv.category_name = inv.category_source = None
    audit(db, "reprocess", inv.id, p.email)
    db.commit()
    process_invoice(db, inv, sync=False)
    return detail(_get(db, invoice_id))


@router.post("/{invoice_id}/mark-paid", response_model=InvoiceDetail)
def mark_paid(invoice_id: str, db: Session = Depends(get_db), p: Principal = Depends(require("reviewer"))):
    from ..db import utcnow
    inv = _get(db, invoice_id)
    inv.payment_status = "unpaid" if inv.payment_status == "paid" else "paid"
    inv.paid_at = utcnow() if inv.payment_status == "paid" else None
    audit(db, f"marked_{inv.payment_status}", inv.id, p.email)
    db.commit()
    return detail(_get(db, invoice_id))


@router.delete("/{invoice_id}")
def delete(invoice_id: str, db: Session = Depends(get_db), p: Principal = Depends(require("admin"))):
    inv = _get(db, invoice_id)
    if inv.status == Status.SYNCED:
        raise HTTPException(409, "Synced invoices cannot be deleted; reject or void them in the accounting system")
    try:
        get_storage().delete(inv.file_path)
    except Exception:
        pass
    audit(db, "deleted", inv.id, p.email, file=inv.file_name, vendor=inv.vendor_name, number=inv.invoice_number)
    db.delete(inv)
    db.commit()
    return {"ok": True}


# --- machine endpoint used by n8n / scripts (registered without prefix in main.py) ----
process_router = APIRouter(tags=["process"])


@process_router.post("/process", response_model=InvoiceDetail)
async def process_endpoint(file: UploadFile = File(...), source: str = Form("api"),
                           sender: Optional[str] = Form(None), subject: Optional[str] = Form(None),
                           sync: Optional[bool] = Form(None), db: Session = Depends(get_db),
                           p: Principal = Depends(require("reviewer"))):
    """Synchronous: stores the file, extracts, validates and returns the result in one call."""
    data = await file.read()
    inv = ingest(db, data, file.filename or "document", file.content_type,
                 source=source if source in ("email", "api", "upload") else "api",
                 source_email=sender, source_subject=subject, actor=sender or p.email)
    process_invoice(db, inv, sync=sync)
    return detail(_get(db, inv.id))
