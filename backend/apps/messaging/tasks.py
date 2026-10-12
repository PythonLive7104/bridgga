"""Celery tasks for mailboxes and replies (PRD sections 42 and 81).

Routed to the ``send`` queue, which exists so a slow crawl or an expensive
model call can never sit in front of outbound delivery -- and reading replies
belongs beside sending for the same reason: both talk to the same provider
over the same connection limits.
"""

from __future__ import annotations

import structlog
from celery import shared_task

from apps.common.tenancy import unscoped

logger = structlog.get_logger(__name__)


@shared_task(name="apps.messaging.tasks.sync_replies", bind=True, max_retries=0)
def sync_replies(self, mailbox_id: int) -> dict[str, object]:
    """Read one mailbox's replies (PRD section 42).

    No automatic retry. A failed read records its reason and the next
    scheduled pass starts from the newest reply already stored, so a missed
    run causes a delay rather than a gap -- and retrying a timed-out IMAP
    connection immediately usually times out again.
    """
    from apps.messaging import sync
    from apps.messaging.models import MailboxConnection

    with unscoped():
        mailbox = (
            MailboxConnection.all_objects.select_related("organization")
            .filter(pk=mailbox_id)
            .first()
        )
        if mailbox is None:
            logger.warning("sync_unknown_mailbox", mailbox_id=mailbox_id)
            return {"error": "unknown mailbox"}
        return sync.sync_mailbox(mailbox=mailbox)


@shared_task(name="apps.messaging.tasks.sync_all_replies", bind=True, max_retries=0)
def sync_all_replies(self) -> dict[str, object]:
    """Read every connected mailbox that can be read.

    Skips the OAuth providers rather than failing on them: until the app
    registration exists, Gmail and Microsoft have no readable source, and
    logging the same refusal every five minutes would bury the real errors.
    """
    from apps.messaging import sync
    from apps.messaging.models import OAUTH_PROVIDERS, MailboxConnection, MailboxStatus

    totals: dict[str, int] = {"mailboxes": 0, "stored": 0, "replies": 0, "errors": 0}
    with unscoped():
        for mailbox in (
            MailboxConnection.all_objects.filter(status=MailboxStatus.CONNECTED)
            .exclude(provider__in=OAUTH_PROVIDERS)
            .select_related("organization")
        ):
            totals["mailboxes"] += 1
            report = sync.sync_mailbox(mailbox=mailbox)
            if report.get("error"):
                totals["errors"] += 1
                continue
            totals["stored"] += int(report.get("stored", 0))
            totals["replies"] += int(report.get("replies", 0))

    logger.info("reply_sync_pass", **totals)
    return totals
