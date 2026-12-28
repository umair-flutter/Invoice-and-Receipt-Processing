"""Due-date payment reminders: a daily digest of approved, unpaid bills that are due soon or overdue."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import Invoice, SessionLocal, Status, audit, get_runtime, utcnow
from .notifications import notify, send_email

log = logging.getLogger("invoiceflow.reminders")
settings = get_settings()


def due_soon(db: Session, days: int | None = None) -> list[Invoice]:
    days = int(get_runtime(db, "reminder_days_before_due")) if days is None else days
    horizon = date.today() + timedelta(days=days)
    return db.scalars(
        select(Invoice).where(
            Invoice.status.in_([Status.APPROVED, Status.SYNCED]),
            Invoice.payment_status == "unpaid",
            Invoice.due_date.is_not(None),
            Invoice.due_date <= horizon,
            Invoice.document_type != "receipt",
        ).order_by(Invoice.due_date)
    ).all()


def run_reminders(db: Session) -> int:
    today = date.today()
    items = [i for i in due_soon(db)
             if i.reminder_sent_at is None or i.reminder_sent_at.date() < today]
    if not items:
        return 0
    lines = []
    for i in items:
        days = (i.due_date - today).days
        when = f"OVERDUE by {-days} day(s)" if days < 0 else ("due TODAY" if days == 0 else f"due in {days} day(s)")
        lines.append(f"- {i.vendor_name} #{i.invoice_number}: {i.currency} {i.total:,.2f} {when} ({i.due_date})")
    body = "Bills that need payment:\n\n" + "\n".join(lines) + f"\n\nOpen: {settings.frontend_url}/?filter=due"
    recipients = [r.strip() for r in settings.reminder_recipients.split(",") if r.strip()]
    send_email(recipients, f"{len(items)} bill(s) due soon", body)
    notify(body)
    for i in items:
        i.reminder_sent_at = utcnow()
        audit(db, "reminder_sent", i.id)
    db.commit()
    return len(items)


async def reminder_loop() -> None:
    while True:
        try:
            db = SessionLocal()
            try:
                n = run_reminders(db)
                if n:
                    log.info("sent reminders for %d bills", n)
            finally:
                db.close()
        except Exception:  # keep the loop alive
            log.exception("reminder run failed")
        await asyncio.sleep(settings.reminder_check_hours * 3600)
