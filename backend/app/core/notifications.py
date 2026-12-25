"""
Email delivery for radar regressions and outcome jobs.

If SMTP is not configured the result is delivery_status=not_configured.
This module never pretends a message was sent.
"""
from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from typing import Optional

from app.core.config import settings

logger = logging.getLogger(__name__)


def notify(
    *,
    subject: str,
    body: str,
    to_email: Optional[str] = None,
    event: str = "notice",
    reply_to: Optional[str] = None,
    sender_name: Optional[str] = None,
    html: Optional[str] = None,
) -> dict:
    recipient = (to_email or settings.NOTIFY_EMAIL or "").strip()
    host = (settings.SMTP_HOST or "").strip()
    sender = (settings.SMTP_FROM or settings.SMTP_USERNAME or "").strip()
    if not host or not sender or not recipient:
        return {
            "event": event,
            "delivery_status": "not_configured",
            "detail": "Set SMTP_HOST, SMTP_FROM, and NOTIFY_EMAIL to send this notice.",
        }
    message = EmailMessage()
    message["Subject"] = subject
    if sender_name:
        from email.utils import formataddr

        message["From"] = formataddr((sender_name, sender))
    else:
        message["From"] = sender
    if reply_to:
        message["Reply-To"] = reply_to
    message["To"] = recipient
    message.set_content(body)
    if html:
        message.add_alternative(html, subtype="html")
    try:
        port = int(settings.SMTP_PORT or 587)
        smtp_cls = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
        with smtp_cls(host, port, timeout=15) as smtp:
            smtp.ehlo()
            # Encrypt whenever the server offers it, not only when logging in.
            if smtp_cls is smtplib.SMTP and smtp.has_extn("starttls"):
                smtp.starttls()
                smtp.ehlo()
            if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
            smtp.send_message(message)
    except Exception as exc:
        logger.warning("Notification %s failed: %s", event, type(exc).__name__)
        return {"event": event, "delivery_status": "failed", "detail": type(exc).__name__}
    return {"event": event, "delivery_status": "sent", "detail": recipient}
