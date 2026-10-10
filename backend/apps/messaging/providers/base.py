"""What a mailbox provider has to do (PRD section 39).

Deliberately two methods. ``verify`` proves the credential works before a
customer is told the mailbox is connected, and ``send`` sends one message.
Reply syncing, thread matching and webhook ingestion are separate concerns
arriving later in Phase 3, and a protocol invented ahead of its callers ends
up wrong.
"""

from __future__ import annotations

import abc
from typing import Any


class MailboxError(RuntimeError):
    """Base for provider failures."""

    retryable = False


class MailboxAuthError(MailboxError):
    """The credential was refused. Retrying will not help."""


class MailboxUnavailable(MailboxError):
    """The provider could not be reached. Worth another attempt later."""

    retryable = True


class NotConfigured(MailboxError):
    """This provider needs platform credentials that are not set."""


class EmailProvider(abc.ABC):
    """One way of sending as a connected mailbox."""

    name: str = "base"

    @abc.abstractmethod
    def verify(self, mailbox: Any) -> None:
        """Prove the credential works, or raise a ``MailboxError``."""

    @abc.abstractmethod
    def send(
        self,
        *,
        mailbox: Any,
        to: str,
        subject: str,
        text: str,
        html: str = "",
        headers: dict[str, str] | None = None,
    ) -> str:
        """Send one message and return the provider's id for it."""


__all__ = [
    "EmailProvider",
    "MailboxAuthError",
    "MailboxError",
    "MailboxUnavailable",
    "NotConfigured",
]
