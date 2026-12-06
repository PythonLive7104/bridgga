"""Choosing a provider for a mailbox (PRD section 39).

Section 39 names seven providers. Five of them -- SMTP, Resend, SendGrid,
Mailgun, Postmark and SES -- are the same implementation with a different
hostname, because they all accept an API key as an SMTP password. Gmail and
Microsoft are genuinely different: connecting needs an OAuth round trip
through an app this platform has registered, and the registration is a
long-lead item the build plan files on day one for exactly this reason.

So the OAuth providers raise ``NotConfigured`` with a message saying what is
missing rather than being absent from the list. A customer choosing Gmail
should be told the integration is not ready, not shown a provider that
silently does nothing -- and a customer with a Gmail app password can connect
today over SMTP, which the message says.
"""

from __future__ import annotations

from typing import Any

from apps.messaging.models import OAUTH_PROVIDERS, SMTP_PROVIDERS, MailboxProvider
from apps.messaging.providers.base import (
    EmailProvider,
    MailboxAuthError,
    MailboxError,
    MailboxUnavailable,
    NotConfigured,
)
from apps.messaging.providers.smtp import SmtpProvider


class OAuthPending(EmailProvider):
    """A provider whose connect flow needs credentials this platform has not got.

    Deliberately explicit rather than missing. The alternative -- omitting
    Gmail from the provider list -- hides a roadmap item behind what looks
    like a product decision, and a customer who tries anyway gets a
    ``KeyError``.
    """

    def __init__(self, provider: str) -> None:
        self.name = provider
        self._label = MailboxProvider(provider).label

    def _unavailable(self) -> NotConfigured:
        return NotConfigured(
            f"{self._label} needs an OAuth app registration, which is not configured "
            f"on this deployment yet. You can connect the same mailbox today over "
            f"SMTP with an app password."
        )

    def verify(self, mailbox: Any) -> None:
        raise self._unavailable()

    def send(self, **kwargs: Any) -> str:
        raise self._unavailable()


def provider_for(mailbox: Any) -> EmailProvider:
    """The provider that can send for this mailbox."""
    if mailbox.provider in SMTP_PROVIDERS:
        return SmtpProvider()
    if mailbox.provider in OAUTH_PROVIDERS:
        from apps.messaging import oauth

        if oauth.app_for(mailbox.provider).configured:
            return SmtpProvider()
        return OAuthPending(mailbox.provider)
    raise MailboxError(f"No provider implementation for {mailbox.provider!r}.")


__all__ = [
    "EmailProvider",
    "MailboxAuthError",
    "MailboxError",
    "MailboxUnavailable",
    "NotConfigured",
    "OAuthPending",
    "SmtpProvider",
    "provider_for",
]
