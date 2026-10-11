"""The scheduler's worker (PRD sections 36 and 81).

Routed to the ``send`` queue, which exists so that a slow crawl or an
expensive model call can never sit in front of outbound delivery.

**Only one pass may run at a time.** The per-mailbox allowance is counted from
the database and then spent message by message; two passes running together
would each read the same count and could overshoot a mailbox's daily limit,
which is a reputation cost that is not recoverable by apologising. A Redis
lock serialises them, and a second pass arriving while one is running simply
does nothing -- there is no backlog to lose, because an unsent message stays
planned and the next pass finds it.

The lock has a timeout rather than being released only on success: a worker
killed mid-pass must not hold the lock until somebody notices.
"""

from __future__ import annotations

import structlog
from celery import shared_task
from django.core.cache import cache

from apps.common.tenancy import unscoped

logger = structlog.get_logger(__name__)

LOCK_KEY = "campaigns:scheduler:run"
#: Comfortably longer than a pass should take, short enough that a dead
#: worker's lock expires before the next beat tick matters.
LOCK_TIMEOUT_SECONDS = 600


@shared_task(
    name="apps.campaigns.tasks.run_scheduler",
    bind=True,
    # No automatic retry. Every message records its own outcome and an unsent
    # one stays planned, so the next scheduled pass is the retry. A Celery
    # retry here would re-run a partially completed pass against counts it
    # has already changed.
    max_retries=0,
)
def run_scheduler(self, limit: int = 200) -> dict[str, object]:
    from apps.campaigns import scheduler

    if not cache.add(LOCK_KEY, "1", LOCK_TIMEOUT_SECONDS):
        logger.info("scheduler_skipped_locked")
        return {"skipped": "another pass is running"}

    try:
        with unscoped():
            report = scheduler.run_due(limit=limit)
        return report.as_dict()
    finally:
        cache.delete(LOCK_KEY)


@shared_task(
    name="apps.campaigns.tasks.plan_campaign_messages",
    bind=True,
    max_retries=0,
)
def plan_campaign_messages(self, campaign_id: int) -> dict[str, object]:
    """Write the next message for every open enrolment in one campaign.

    Separate from ``run_scheduler`` because planning is cheap, idempotent and
    safe to run at any time, while sending is none of those things.
    """
    from apps.campaigns import scheduler
    from apps.campaigns.models import Campaign

    with unscoped():
        campaign = (
            Campaign.all_objects.select_related("organization").filter(pk=campaign_id).first()
        )
        if campaign is None:
            logger.warning("plan_unknown_campaign", campaign_id=campaign_id)
            return {"planned": 0, "error": "unknown campaign"}
        planned = scheduler.plan_campaign(campaign)

    return {"planned": planned, "campaign_id": campaign_id}


@shared_task(name="apps.campaigns.tasks.plan_all_running", bind=True, max_retries=0)
def plan_all_running(self) -> dict[str, object]:
    """Keep every running campaign's next step planned.

    The scheduler sends what has been planned; this is what keeps there being
    something to send as each sequence step comes due.
    """
    from apps.campaigns import scheduler
    from apps.campaigns.models import SENDABLE_STATUSES, Campaign

    planned = 0
    with unscoped():
        for campaign in Campaign.all_objects.filter(status__in=SENDABLE_STATUSES).select_related(
            "organization"
        ):
            planned += scheduler.plan_campaign(campaign)

    logger.info("planned_all_running", planned=planned)
    return {"planned": planned}


__all__ = ["plan_all_running", "plan_campaign_messages", "run_scheduler"]
