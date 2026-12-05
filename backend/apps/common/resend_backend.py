"""Django email backend for Resend's HTTP API.

Used for the product's own mail: signup verification, password reset, team
invitations. It is not the campaign send path -- that is each customer's own
mailbox (apps.messaging.providers), because a cold campaign sent from our
Resend account would put every customer's reputation on one sending domain.

HTTP rather than Resend's SMTP relay: one request returns a message id or a
reason, where SMTP gives a connection that either worked or did not.
"""

from __future__ import annotations

import logging

import httpx
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend
from django.core.mail.message import EmailMessage, EmailMultiAlternatives

logger = logging.getLogger(__name__)

API_URL = "https://api.resend.com/emails"


def _payload(message: EmailMessage) -> dict:
    payload: dict = {
        "from": message.from_email or settings.DEFAULT_FROM_EMAIL,
        "to": list(message.to),
        "subject": message.subject,
    }
    if message.cc:
        payload["cc"] = list(message.cc)
    if message.bcc:
        payload["bcc"] = list(message.bcc)
    if message.reply_to:
        payload["reply_to"] = list(message.reply_to)

    html = None
    if isinstance(message, EmailMultiAlternatives):
        for content, mimetype in message.alternatives:
            if mimetype == "text/html":
                html = content
                break
    if message.content_subtype == "html":
        html = message.body
    else:
        payload["text"] = message.body
    if html is not None:
        payload["html"] = html

    # Resend accepts custom headers as a flat mapping. Keep only the ones the
    # caller set deliberately (List-Unsubscribe and similar).
    if message.extra_headers:
        payload["headers"] = {k: str(v) for k, v in message.extra_headers.items()}
    return payload


class ResendEmailBackend(BaseEmailBackend):
    def __init__(self, api_key: str | None = None, timeout: float = 15.0, **kwargs):
        super().__init__(**kwargs)
        self.api_key = api_key or getattr(settings, "RESEND_API_KEY", "")
        self.timeout = timeout

    def send_messages(self, email_messages) -> int:
        if not email_messages:
            return 0
        if not self.api_key:
            if self.fail_silently:
                return 0
            raise ValueError("RESEND_API_KEY is not set")

        sent = 0
        headers = {"Authorization": f"Bearer {self.api_key}"}
        with httpx.Client(timeout=self.timeout, headers=headers) as client:
            for message in email_messages:
                if not message.recipients():
                    continue
                try:
                    response = client.post(API_URL, json=_payload(message))
                    response.raise_for_status()
                except httpx.HTTPError as exc:
                    # Never log the message body or the key; the status and
                    # Resend's own explanation are enough to act on.
                    detail = ""
                    if isinstance(exc, httpx.HTTPStatusError):
                        detail = exc.response.text[:300]
                    logger.error(
                        "resend_send_failed status_detail=%s error=%s", detail, type(exc).__name__
                    )
                    if not self.fail_silently:
                        raise
                    continue
                sent += 1
        return sent
