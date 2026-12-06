"""Fetching replies (PRD section 42).

Section 42 names four sources. They are not equal, and the differences are
what this module is about.

**IMAP works today.** Every provider in 3.2 that accepts an API key as an SMTP
password also offers IMAP, and a customer with a Gmail app password can use it
too. It needs no OAuth registration, so it is the one that ships.

**Inbound webhooks work today** where the provider offers them, and reuse
3.7's signature verification wholesale -- the endpoint that receives a reply
has the same property as the one that receives a bounce: it can act on a
customer's behalf, so an unsigned request must do nothing.

**Gmail and Microsoft Graph need an OAuth app registration** this deployment
does not have, which is the long-lead item the build plan files on day one.
They raise with an explanation rather than being absent from the list, exactly
as sending does in 3.2 -- and the message names the IMAP route that works
right now, because a customer with a Gmail mailbox has a way forward today.

## Reading is bounded, deliberately

``fetch_since`` asks for messages newer than the last one seen and caps how
many it will take. An unbounded first sync on a mailbox with ten years of
history would pull everything, thread almost none of it, and spend an hour
doing it. The cap is per run and the next run continues, so a large mailbox
catches up over several passes instead of blocking one.

**Nothing is deleted or marked read.** The mailbox belongs to the customer
and may be the one they read by hand; a sync that marked messages read would
hide a real conversation from the person having it. Seen state is tracked on
our side, by Message-ID.
"""

from __future__ import annotations

import email
import imaplib
import re
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from email.utils import getaddresses, parsedate_to_datetime
from typing import Any

import structlog
from django.utils import timezone

from apps.messaging.inbound import Inbound
from apps.messaging.models import OAUTH_PROVIDERS, MailboxProvider
from apps.messaging.providers.base import MailboxError

logger = structlog.get_logger(__name__)

#: Most a single run will take. A mailbox with a long history catches up over
#: several passes rather than blocking one for an hour.
MAX_PER_RUN = 100

#: How far back a first sync looks. Older than this and a reply is not a reply
#: to anything this product sent.
FIRST_SYNC_WINDOW = timedelta(days=30)

IMAP_TIMEOUT = 30

#: IMAP hosts for the providers whose endpoint is fixed, so a customer pasting
#: a key does not also have to look one up. Mirrors ``SMTP_DEFAULTS``.
IMAP_DEFAULTS: dict[str, tuple[str, int]] = {
    MailboxProvider.GMAIL: ("imap.gmail.com", 993),
    MailboxProvider.MICROSOFT: ("outlook.office365.com", 993),
}


class SyncError(Exception):
    """Reading this mailbox failed."""


class NotConfigured(SyncError):
    """This source needs credentials this deployment has not got."""


def _header(message: Any, name: str) -> str:
    """One header, decoded, with encoded words resolved.

    A subject in Arabic or French arrives RFC 2047 encoded, and threading on
    a normalised subject needs the real characters rather than
    ``=?UTF-8?B?...?=``.
    """
    raw = message.get(name)
    if not raw:
        return ""
    try:
        return str(make_header(decode_header(raw))).strip()
    except Exception:
        return str(raw).strip()


def _body(message: Any) -> str:
    """The plain-text body, falling back to stripped HTML.

    Prefers ``text/plain`` because that is what a person typed. The HTML
    fallback is crude on purpose: it feeds quote-stripping and an opt-out
    check, neither of which needs markup.
    """
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain" and not part.get_filename():
                try:
                    return part.get_content()
                except Exception:
                    payload = part.get_payload(decode=True) or b""
                    return payload.decode(part.get_content_charset() or "utf-8", "replace")
        for part in message.walk():
            if part.get_content_type() == "text/html":
                payload = part.get_payload(decode=True) or b""
                html = payload.decode(part.get_content_charset() or "utf-8", "replace")
                return re.sub(r"<[^>]+>", " ", html)
        return ""

    try:
        content = message.get_content()
    except Exception:
        payload = message.get_payload(decode=True) or b""
        content = payload.decode(message.get_content_charset() or "utf-8", "replace")
    if message.get_content_type() == "text/html":
        return re.sub(r"<[^>]+>", " ", content)
    return content


def _received_at(message: Any) -> datetime:
    try:
        parsed = parsedate_to_datetime(message.get("Date"))
    except Exception:
        return timezone.now()
    if parsed is None:
        return timezone.now()
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.get_current_timezone())


def to_inbound(raw: bytes, *, source: str = "imap") -> Inbound | None:
    """One RFC 822 message as an ``Inbound``.

    Returns ``None`` for a message with no Message-ID: that is the
    idempotency key, and without one a re-sync would store the same reply
    again and stop a sequence twice.
    """
    message = email.message_from_bytes(raw)

    message_id = _header(message, "Message-ID")
    if not message_id:
        return None

    senders = getaddresses([message.get("From") or ""])
    from_name, from_address = senders[0] if senders else ("", "")
    recipients = getaddresses([message.get("To") or ""])

    return Inbound(
        rfc_message_id=message_id,
        from_address=(from_address or "").strip().lower(),
        from_name=from_name.strip(),
        to_address=(recipients[0][1] if recipients else "").strip().lower(),
        subject=_header(message, "Subject"),
        body=_body(message),
        in_reply_to=_header(message, "In-Reply-To"),
        references=_header(message, "References"),
        received_at=_received_at(message),
        headers={key.lower(): str(value) for key, value in message.items()},
        source=source,
    )


def imap_host(mailbox: Any) -> tuple[str, int]:
    """Where to read this mailbox from.

    Falls back to the SMTP host with ``smtp`` swapped for ``imap``, which is
    right for most providers and wrong quietly for a few -- so the explicit
    table above covers the ones that matter and the guess is a last resort.
    """
    if mailbox.provider in IMAP_DEFAULTS:
        return IMAP_DEFAULTS[mailbox.provider]
    host = (mailbox.host or "").strip()
    if host.startswith("smtp."):
        return "imap." + host[len("smtp.") :], 993
    return host, 993


def fetch_imap(
    *, mailbox: Any, since: datetime | None = None, limit: int = MAX_PER_RUN
) -> list[Inbound]:
    """Read recent messages over IMAP.

    Opens the folder read-only, so nothing is marked read or moved. The
    mailbox may be the one a human reads by hand, and a sync that changed its
    state would hide a real conversation from the person having it.
    """
    host, port = imap_host(mailbox)
    if not host:
        raise SyncError("No IMAP host is configured for this mailbox.")

    use_oauth = mailbox.provider in OAUTH_PROVIDERS
    secret = mailbox.get_secret()
    if not secret:
        raise SyncError("The mailbox has no stored credential.")

    since = since or (timezone.now() - FIRST_SYNC_WINDOW)
    results: list[Inbound] = []

    try:
        connection = imaplib.IMAP4_SSL(host, port, timeout=IMAP_TIMEOUT)
    except Exception as exc:
        raise SyncError(f"Could not reach {host}: {exc}") from exc

    try:
        try:
            if use_oauth:
                from apps.messaging import oauth

                token = oauth.access_token(mailbox)
                login = oauth.xoauth2_string(mailbox.email_address, token).encode()
                connection.authenticate("XOAUTH2", lambda _: login)
            else:
                connection.login(mailbox.username or mailbox.email_address, secret)
        except MailboxError as exc:
            raise SyncError(str(exc)) from exc
        except imaplib.IMAP4.error as exc:
            raise SyncError(f"The server rejected the credentials: {exc}") from exc

        # Read-only. See the docstring.
        connection.select("INBOX", readonly=True)
        status, data = connection.search(None, "SINCE", since.strftime("%d-%b-%Y"))
        if status != "OK":
            raise SyncError("The server refused the search.")

        ids = (data[0] or b"").split()
        # Newest first, then capped: a long backlog should surface the most
        # recent replies on the first pass rather than the oldest.
        for message_id in reversed(ids[-limit:]):
            status, payload = connection.fetch(message_id, "(RFC822)")
            if status != "OK" or not payload:
                continue
            for part in payload:
                if isinstance(part, tuple) and part[1]:
                    parsed = to_inbound(part[1], source="imap")
                    if parsed is not None:
                        results.append(parsed)
                    break
    finally:
        try:
            connection.logout()
        except Exception as exc:
            # The messages are already read and returned. A server that
            # refuses a clean logout has not cost us anything, and raising
            # here would discard a successful fetch over a goodbye.
            logger.debug("imap_logout_failed", host=host, error=str(exc)[:120])

    return results


def _oauth_configured(provider: str) -> bool:
    from apps.messaging import oauth

    return oauth.app_for(provider).configured


def fetch(
    *, mailbox: Any, since: datetime | None = None, limit: int = MAX_PER_RUN
) -> list[Inbound]:
    """Read replies for this mailbox from whichever source it supports."""
    if mailbox.provider in OAUTH_PROVIDERS and not _oauth_configured(mailbox.provider):
        label = MailboxProvider(mailbox.provider).label
        raise NotConfigured(
            f"Reading replies from {label} needs an OAuth app registration, which "
            f"is not configured on this deployment yet. You can read the same "
            f"mailbox today over IMAP with an app password."
        )
    return fetch_imap(mailbox=mailbox, since=since, limit=limit)


def last_seen(mailbox: Any) -> datetime | None:
    """When this mailbox last produced a reply we stored.

    The next sync starts from here rather than from a stored cursor, so a
    lost or stale cursor cannot cause a gap -- the data is the cursor.
    """
    from apps.messaging.conversation_models import InboundMessage

    newest = (
        InboundMessage.all_objects.filter(mailbox=mailbox)
        .order_by("-received_at")
        .values_list("received_at", flat=True)
        .first()
    )
    if newest is None:
        return None
    # A day of overlap, because IMAP's SINCE has day granularity and a
    # message that arrived later the same day would otherwise be skipped.
    return newest - timedelta(days=1)


def sync_mailbox(*, mailbox: Any, limit: int = MAX_PER_RUN) -> dict[str, Any]:
    """Read and ingest this mailbox's replies.

    Returns a report rather than raising for a connection failure: a sync
    that cannot reach one mailbox should not stop the pass over the others,
    and the reason belongs on the record for somebody to read.
    """
    from apps.messaging import inbound as inbound_services

    try:
        messages = fetch(mailbox=mailbox, since=last_seen(mailbox), limit=limit)
    except SyncError as exc:
        logger.warning(
            "reply_sync_failed",
            mailbox=mailbox.email_address,
            provider=mailbox.provider,
            error=str(exc)[:200],
        )
        return {"error": str(exc)[:255], "stored": 0}

    report = inbound_services.ingest(mailbox=mailbox, messages=messages)
    return {"fetched": len(messages), **report.as_dict()}


__all__ = [
    "FIRST_SYNC_WINDOW",
    "IMAP_DEFAULTS",
    "MAX_PER_RUN",
    "NotConfigured",
    "SyncError",
    "fetch",
    "fetch_imap",
    "imap_host",
    "last_seen",
    "sync_mailbox",
    "to_inbound",
]
