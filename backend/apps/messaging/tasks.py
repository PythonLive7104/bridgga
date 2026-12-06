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

    Skips an OAuth provider whose app is not configured on this deployment,
    rather than failing on it: it has no readable source, and logging the same
    refusal every five minutes would bury the real errors.
    """
    from apps.messaging import oauth, sync
    from apps.messaging.models import MailboxConnection, MailboxStatus

    unreadable = [p for p, ok in oauth.availability().items() if not ok]

    totals: dict[str, int] = {"mailboxes": 0, "stored": 0, "replies": 0, "errors": 0}
    with unscoped():
        for mailbox in (
            MailboxConnection.all_objects.filter(status=MailboxStatus.CONNECTED)
            .exclude(provider__in=unreadable)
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


@shared_task(
    name="apps.messaging.tasks.classify_inbound",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def classify_inbound(self, inbound_id: int) -> dict[str, object]:
    """Label one arrived reply (PRD section 42).

    Out of band on purpose. A provider posting an inbound webhook wants a 200
    inside a few seconds, and a paid model call inside that handler turns
    somebody else's timeout into our lost reply -- then re-charges it on the
    retry. See ``classification`` for the rest of the reasoning.

    Retried, unlike ``sync_replies``: a classification is one short call with
    nothing to resume, so a transient provider error is worth asking again,
    and the body of the reply will still be there in a minute.
    """
    from apps.messaging import classification
    from apps.messaging.conversation_models import InboundMessage

    with unscoped():
        row = (
            InboundMessage.all_objects.select_related("organization", "conversation", "person")
            .filter(pk=inbound_id)
            .first()
        )
        if row is None:
            logger.warning("classify_unknown_inbound", inbound_id=inbound_id)
            return {"error": "unknown inbound message"}

        outcome = classification.classify_reply(row=row)
        return {
            "category": outcome.category,
            "decided_by": outcome.decided_by,
            "suppressed": bool(outcome.suppressed),
            "problems": outcome.problems,
        }


@shared_task(name="apps.messaging.tasks.classify_pending_replies", bind=True, max_retries=0)
def classify_pending_replies(self, limit: int = 200, retry_failed: bool = False) -> dict[str, int]:
    """Catch up on replies nobody has labelled.

    The safety net under ``classify_inbound``. A task lost to a worker
    restart, or a reply stored before this feature existed, leaves a row with
    no label and no timestamp, and without a sweep it stays that way for
    ever. Bounded, because the only thing worse than an unclassified inbox is
    an unbounded bill.

    ``retry_failed`` is for running by hand after an outage: the scheduled
    pass leaves failures alone, because a reply the provider refuses will go
    on being refused and retrying every failure on every pass would spend
    money in a loop.
    """
    from apps.messaging import classification

    with unscoped():
        totals = classification.classify_pending(limit=limit, retry_failed=retry_failed)

    logger.info("reply_classification_pass", retry_failed=retry_failed, **totals)
    return totals
