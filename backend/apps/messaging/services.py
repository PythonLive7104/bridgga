"""Connecting and checking a mailbox (PRD section 39)."""

from __future__ import annotations

from typing import Any

import structlog
from django.utils import timezone

from apps.common.tenancy import tenant_context
from apps.messaging.dns_checks import check_domain
from apps.messaging.models import SMTP_DEFAULTS, MailboxConnection, MailboxStatus
from apps.messaging.providers import provider_for
from apps.messaging.providers.base import MailboxError

logger = structlog.get_logger(__name__)


def apply_provider_defaults(mailbox: MailboxConnection) -> MailboxConnection:
    """Fill in the host and port for providers whose endpoint is fixed.

    A customer pasting an API key should not also have to look up
    ``smtp.resend.com``. Anything they did set is left alone.
    """
    host, port, username = SMTP_DEFAULTS.get(mailbox.provider, ("", 0, ""))
    if host and not mailbox.host:
        mailbox.host = host
    if port and not mailbox.port:
        mailbox.port = port
    if username and not mailbox.username:
        mailbox.username = username
    return mailbox


def verify_mailbox(*, mailbox: MailboxConnection, provider: Any = None) -> MailboxConnection:
    """Prove the credential works before telling anybody it is connected.

    The alternative is discovering a typo at the moment a campaign launches,
    which is the worst time for a customer to find out.
    """
    sender = provider or provider_for(mailbox)

    with tenant_context(organization=mailbox.organization):
        try:
            sender.verify(mailbox)
        except MailboxError as exc:
            mailbox.status = MailboxStatus.ERROR
            mailbox.last_error = str(exc)[:255]
            mailbox.save(update_fields=["status", "last_error", "updated_at"])
            from apps.notifications.models import Kind
            from apps.notifications.service import notify

            notify(
                organization=mailbox.organization,
                kind=Kind.INTEGRATION_ERROR,
                title=f"Mailbox {mailbox.email_address} could not connect",
                body=str(exc)[:255],
                link="/integrations",
                dedupe_key=f"mailbox-error:{mailbox.public_id}:{timezone.localdate()}",
            )
            logger.info(
                "mailbox_verification_failed",
                mailbox=mailbox.email_address,
                error=str(exc)[:120],
            )
            return mailbox

        mailbox.status = MailboxStatus.CONNECTED
        mailbox.last_error = ""
        mailbox.verified_at = timezone.now()
        mailbox.save(update_fields=["status", "last_error", "verified_at", "updated_at"])

    logger.info("mailbox_verified", mailbox=mailbox.email_address, provider=mailbox.provider)
    return mailbox


def refresh_domain_report(*, mailbox: MailboxConnection, **kwargs: Any) -> MailboxConnection:
    """Re-read what the sending domain publishes (PRD section 39)."""
    report = check_domain(mailbox.domain, provider=mailbox.provider, **kwargs)

    with tenant_context(organization=mailbox.organization):
        mailbox.domain_report = report.as_dict()
        mailbox.domain_checked_at = timezone.now()
        mailbox.save(update_fields=["domain_report", "domain_checked_at", "updated_at"])
    return mailbox


__all__ = ["apply_provider_defaults", "refresh_domain_report", "verify_mailbox"]
