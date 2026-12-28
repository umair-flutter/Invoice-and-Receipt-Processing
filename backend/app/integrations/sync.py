"""Push approved invoices to the configured accounting system."""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from ..db import Invoice, Status, Vendor, audit, get_runtime, utcnow
from ..services.notifications import notify
from .oauth import AttachmentError, IntegrationError

log = logging.getLogger("invoiceflow.sync")


def provider_client(db: Session, provider: str | None = None):
    provider = provider or get_runtime(db, "accounting_provider")
    if provider == "quickbooks":
        from .quickbooks import QBOClient
        return provider, QBOClient(db)
    if provider == "xero":
        from .xero import XeroClient
        return provider, XeroClient(db)
    raise IntegrationError("No accounting provider is configured")


def sync_invoice(db: Session, inv: Invoice, actor: str = "system") -> Invoice:
    if inv.status not in (Status.APPROVED, Status.FAILED):
        raise IntegrationError(f"Only approved invoices can be synced (status is {inv.status})")
    inv.sync_attempts = (inv.sync_attempts or 0) + 1
    vendor = db.get(Vendor, inv.vendor_id) if inv.vendor_id else None
    provider = None
    try:
        provider, client = provider_client(db)
        external_id = client.push(inv, vendor)
        inv.status, inv.external_id, inv.external_provider = Status.SYNCED, external_id, provider
        inv.synced_at, inv.error = utcnow(), None
        audit(db, "synced", inv.id, actor, provider=provider, external_id=external_id)
    except AttachmentError as exc:
        inv.status, inv.external_id, inv.external_provider = Status.SYNCED, exc.external_id, provider
        inv.synced_at, inv.error = utcnow(), str(exc)
        audit(db, "synced_without_attachment", inv.id, actor, provider=provider, error=str(exc))
    except IntegrationError as exc:
        inv.status, inv.error = Status.FAILED, str(exc)
        audit(db, "sync_failed", inv.id, actor, provider=provider, error=str(exc))
        notify(f"Sync failed for {inv.vendor_name} #{inv.invoice_number}: {exc}")
    except Exception as exc:  # network errors etc.
        log.exception("sync crashed")
        inv.status, inv.error = Status.FAILED, f"Unexpected sync error: {exc}"
        audit(db, "sync_failed", inv.id, actor, provider=provider, error=str(exc))
    db.commit()
    return inv


def retry_failed(db: Session) -> int:
    """Retry FAILED syncs (network blips, expired tokens fixed by reconnecting) up to sync_max_attempts."""
    from sqlalchemy import select

    from ..config import get_settings

    if get_runtime(db, "accounting_provider") == "none":
        return 0
    rows = db.scalars(select(Invoice).where(
        Invoice.status == Status.FAILED,
        Invoice.sync_attempts < get_settings().sync_max_attempts,
    )).all()
    done = 0
    for inv in rows:
        sync_invoice(db, inv, "auto-retry")
        done += inv.status == Status.SYNCED
    return done


async def retry_loop() -> None:
    import asyncio

    from ..config import get_settings
    from ..db import SessionLocal

    minutes = get_settings().sync_retry_minutes
    while True:
        await asyncio.sleep(minutes * 60)
        try:
            def run() -> int:
                with SessionLocal() as db:
                    return retry_failed(db)
            n = await asyncio.to_thread(run)
            if n:
                log.info("auto-retry synced %d invoices", n)
        except Exception:
            log.exception("sync retry run failed")
