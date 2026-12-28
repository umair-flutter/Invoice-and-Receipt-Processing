"""Slack + email notifications. Both are optional; failures are logged, never raised."""
from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

import httpx

from ..config import get_settings

log = logging.getLogger("invoiceflow.notify")
settings = get_settings()


def notify(text: str) -> None:
    if not settings.slack_webhook_url:
        return
    try:
        httpx.post(settings.slack_webhook_url, json={"text": text}, timeout=10)
    except httpx.HTTPError as exc:
        log.warning("slack notify failed: %s", exc)


def send_email(to: list[str], subject: str, body: str, html: str | None = None) -> bool:
    if not settings.smtp_host or not to:
        log.info("email skipped (SMTP not configured): %s", subject)
        return False
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as s:
            s.starttls()
            if settings.smtp_user:
                s.login(settings.smtp_user, settings.smtp_password)
            s.send_message(msg)
        return True
    except (smtplib.SMTPException, OSError) as exc:
        log.warning("email failed: %s", exc)
        return False
