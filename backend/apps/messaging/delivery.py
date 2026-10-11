"""The send path (PRD sections 39, 62 and 63).

**This is the only module in the product allowed to construct an outbound
marketing message**, and an architecture test in ``tests/test_compliance.py``
fails the build if that stops being true. Everything that wants to send calls
``send_message`` and nothing else, so there is exactly one place where the
suppression check can be forgotten -- and it is checked here, first, before a
connection is opened.

The order of operations is the design:

1. the compliance guard, before anything else and before any network call;
2. the mailbox's own limits -- status, warmup allowance, sending window;
3. the unsubscribe headers, attached to every message rather than left to
   whoever wrote the template;
4. only then, the provider.

Each step before the provider is cheap and local, so a blocked recipient
costs nothing and a misconfigured mailbox fails before it touches the
network.

**Nothing here retries.** A retry on an unknown failure is how one message
becomes four in somebody's inbox. The caller records the outcome and decides;
the scheduler in section 36 owns retry policy, with a record of what was
already attempted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import structlog
from django.utils import timezone

from apps.compliance import tokens as unsubscribe_tokens
from apps.compliance.guard import Suppressed, assert_sendable
from apps.messaging.models import MailboxConnection, MailboxStatus

logger = structlog.get_logger(__name__)


class NotSendable(Exception):
    """The mailbox cannot send this now. Distinct from the recipient being blocked."""


@dataclass(slots=True)
class OutboundMessage:
    """One message, before it has a provider."""

    to: str
    subject: str
    text: str
    html: str = ""
    #: Identifiers carried into the unsubscribe token, so an opt-out can say
    #: which campaign prompted it.
    campaign_id: str = ""
    message_id: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    person: Any = None


@dataclass(slots=True)
class SendResult:
    sent: bool
    to: str
    provider_message_id: str = ""
    error: str = ""
    blocked_reason: str = ""

    @property
    def blocked(self) -> bool:
        return not self.sent and bool(self.blocked_reason)


def check_mailbox(
    mailbox: MailboxConnection, *, at: Any = None, ignore_window: bool = False
) -> None:
    """Raise ``NotSendable`` unless this mailbox may send right now."""
    if mailbox.status != MailboxStatus.CONNECTED:
        raise NotSendable(f"The mailbox is {mailbox.get_status_display().lower()}.")
    if not mailbox.has_secret:
        raise NotSendable("The mailbox has no stored credential.")
    if not ignore_window and not mailbox.within_sending_window(at):
        raise NotSendable("Outside this mailbox's sending hours.")


def footer_text(*, organization: Any, unsubscribe_url: str, postal_address: str = "") -> str:
    """The footer every marketing message carries (PRD section 62).

    Built here rather than left to a template, because "every message must
    carry a working opt-out" is a legal requirement in every regime in
    section 62 and a template is a place somebody deletes a line from.
    """
    lines = ["", "---", f"Sent by {organization.name}."]
    if postal_address:
        # Required outright by CAN-SPAM and CASL; see RegionalPolicy.
        lines.append(postal_address)
    lines.append(f"To stop receiving these: {unsubscribe_url}")
    return "\n".join(lines)


def send_message(
    *,
    mailbox: MailboxConnection,
    message: OutboundMessage,
    provider: Any = None,
    channel: str = "email",
    ignore_window: bool = False,
    postal_address: str = "",
    at: Any = None,
) -> SendResult:
    """Send one message, or explain why it was not sent.

    Returns rather than raises for a blocked recipient: a campaign sending to
    four hundred people will legitimately skip some, and that is an outcome
    to record, not an exception to handle four hundred times. A broken
    mailbox *does* raise, because it is not a per-recipient condition and
    continuing would fail identically for everybody.

    ``at`` is the moment the caller is reasoning about, and it defaults to
    now. A scheduler that decided a mailbox was inside its window and then
    had this function re-read the wall clock would be two components
    disagreeing about what time it is -- which at a window boundary means a
    message approved at 17:59:59 raises here, and in a batch that takes the
    rest of the pass down with it.
    """
    organization = mailbox.organization

    # 1. Compliance first, before a connection is opened. The cheapest check
    #    and the one with the highest cost of being skipped.
    try:
        address = assert_sendable(
            organization=organization,
            address=message.to,
            channel=channel,
            person=message.person,
        )
    except Suppressed as exc:
        logger.info(
            "send_blocked",
            organization_id=str(organization.public_id),
            reason=exc.reason,
            mailbox=mailbox.email_address,
        )
        return SendResult(sent=False, to=message.to, blocked_reason=exc.reason)

    # 2. The mailbox's own limits, against the caller's clock.
    check_mailbox(mailbox, at=at, ignore_window=ignore_window)

    # 3. The opt-out, on every message, as a header and in the body.
    token = unsubscribe_tokens.make_token(
        organization=organization,
        address=address,
        message_id=message.message_id,
        campaign_id=message.campaign_id,
    )
    url = unsubscribe_tokens.unsubscribe_url(token=token)
    headers = {
        **unsubscribe_tokens.list_unsubscribe_headers(token=token),
        **message.headers,
    }
    text = message.text + footer_text(
        organization=organization, unsubscribe_url=url, postal_address=postal_address
    )

    # 4. The provider.
    sender = provider or get_provider(mailbox)
    try:
        provider_id = sender.send(
            mailbox=mailbox,
            to=address,
            subject=message.subject,
            text=text,
            html=message.html,
            headers=headers,
        )
    except Exception as exc:
        logger.warning(
            "send_failed",
            organization_id=str(organization.public_id),
            mailbox=mailbox.email_address,
            error=str(exc)[:200],
        )
        return SendResult(sent=False, to=address, error=str(exc)[:255])

    MailboxConnection.all_objects.filter(pk=mailbox.pk).update(
        sent_total=mailbox.sent_total + 1, last_sent_at=timezone.now()
    )
    logger.info(
        "message_sent",
        organization_id=str(organization.public_id),
        mailbox=mailbox.email_address,
        campaign=message.campaign_id,
    )
    return SendResult(sent=True, to=address, provider_message_id=provider_id)


def get_provider(mailbox: MailboxConnection) -> Any:
    """The provider that can send for this mailbox."""
    from apps.messaging.providers import provider_for

    return provider_for(mailbox)


__all__ = [
    "NotSendable",
    "OutboundMessage",
    "SendResult",
    "check_mailbox",
    "footer_text",
    "get_provider",
    "send_message",
]
