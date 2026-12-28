"""Built-in IMAP inbox watcher (alternative to the n8n Gmail trigger).

Polls a mailbox for UNSEEN messages, ingests every PDF/image attachment, then marks the mail as seen.
"""
from __future__ import annotations

import asyncio
import email
import imaplib
import logging
from email.header import decode_header, make_header
from email.utils import parseaddr

from ..config import get_settings
from ..db import SessionLocal
from ..extraction.document import ALLOWED_MIMES, sniff_mime

log = logging.getLogger("invoiceflow.imap")
settings = get_settings()


def sender_allowed(sender: str) -> bool:
    allowed = [d.strip().lower() for d in settings.allowed_sender_domains.split(",") if d.strip()]
    if not allowed:
        return True
    domain = sender.rsplit("@", 1)[-1].lower()
    return any(domain == d or domain.endswith("." + d) for d in allowed)


def extract_attachments(msg: email.message.Message) -> list[tuple[str, bytes, str]]:
    out = []
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        filename = part.get_filename()
        if filename:
            filename = str(make_header(decode_header(filename)))
        payload = part.get_payload(decode=True)
        if not payload:
            continue
        mime = sniff_mime(payload, part.get_content_type(), filename or "")
        if mime in ALLOWED_MIMES and (filename or part.get("Content-Disposition")):
            if len(payload) < 15_000 and mime.startswith("image/"):
                continue  # skip logos / signature images
            out.append((filename or f"attachment.{mime.split('/')[-1]}", payload, mime))
    return out


def poll_once() -> int:
    from ..pipeline import DuplicateFileError, ingest, process

    count = 0
    box = imaplib.IMAP4_SSL(settings.imap_host, settings.imap_port)
    try:
        box.login(settings.imap_user, settings.imap_password)
        box.select(settings.imap_folder)
        _, data = box.search(None, "UNSEEN")
        for num in data[0].split():
            _, msg_data = box.fetch(num, "(RFC822)")
            msg = email.message_from_bytes(msg_data[0][1])
            sender = parseaddr(msg.get("From", ""))[1]
            subject = str(make_header(decode_header(msg.get("Subject", ""))))
            if not sender_allowed(sender):
                log.info("ignored mail from %s", sender)
                box.store(num, "+FLAGS", "\\Seen")
                continue
            for filename, payload, mime in extract_attachments(msg):
                db = SessionLocal()
                try:
                    inv = ingest(db, payload, filename, mime, source="email",
                                 source_email=sender, source_subject=subject, actor=sender)
                    process(inv.id)
                    count += 1
                except DuplicateFileError:
                    log.info("duplicate attachment %s from %s skipped", filename, sender)
                except Exception:
                    log.exception("failed to ingest %s", filename)
                finally:
                    db.close()
            box.store(num, "+FLAGS", "\\Seen")
    finally:
        try:
            box.logout()
        except Exception:
            pass
    return count


async def inbox_loop() -> None:
    while True:
        try:
            n = await asyncio.to_thread(poll_once)
            if n:
                log.info("ingested %d attachments from inbox", n)
        except Exception:
            log.exception("inbox poll failed")
        await asyncio.sleep(settings.imap_poll_seconds)
