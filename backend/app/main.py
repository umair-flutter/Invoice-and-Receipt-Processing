"""FastAPI entry point.  Run:  uvicorn app.main:app --reload"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from .config import get_settings
from .db import SessionLocal, get_db, init_db
from .routers import admin, integrations, invoices, reports
from .security import Principal, ensure_admin_user, require

settings = get_settings()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("invoiceflow")


def bootstrap() -> None:
    init_db()
    with SessionLocal() as db:
        ensure_admin_user(db)


if settings.serverless:
    # Serverless platforms (Vercel) may not send lifespan events: prepare the database at import.
    bootstrap()


@asynccontextmanager
async def lifespan(app: FastAPI):
    bootstrap()
    if settings.jwt_secret == "change-me-in-production" and settings.environment == "production":
        raise RuntimeError("Set JWT_SECRET before running in production")

    tasks = []
    if settings.environment != "test" and not settings.serverless:
        from .integrations.sync import retry_loop
        from .pipeline import recover_stuck
        from .services.reminders import reminder_loop
        tasks.append(asyncio.create_task(asyncio.to_thread(recover_stuck)))
        tasks.append(asyncio.create_task(reminder_loop()))
        tasks.append(asyncio.create_task(retry_loop()))
        if settings.imap_enabled:
            from .services.email_inbox import inbox_loop
            tasks.append(asyncio.create_task(inbox_loop()))
            log.info("IMAP inbox watcher started for %s", settings.imap_user)
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title=f"{settings.app_name} API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

app.include_router(invoices.process_router)
app.include_router(invoices.router)
app.include_router(admin.router)
app.include_router(integrations.router)
app.include_router(reports.router)


@app.get("/health", tags=["system"])
def health():
    return {"ok": True, "llm_provider": settings.llm_provider, "storage": settings.storage_backend}


@app.post("/sync/retry", tags=["system"])
def retry_failed_syncs(db: Session = Depends(get_db), _: Principal = Depends(require("approver"))):
    from .integrations.sync import retry_failed
    return {"synced": retry_failed(db)}


@app.post("/reminders/run", tags=["system"])
def run_reminders_now(db: Session = Depends(get_db), _: Principal = Depends(require("approver"))):
    from .services.reminders import run_reminders
    return {"sent": run_reminders(db)}


@app.post("/inbox/poll", tags=["system"])
async def poll_inbox_now(_: Principal = Depends(require("admin"))):
    if not settings.imap_host:
        return {"ingested": 0, "error": "IMAP is not configured"}
    from .services.email_inbox import poll_once
    return {"ingested": await asyncio.to_thread(poll_once)}
