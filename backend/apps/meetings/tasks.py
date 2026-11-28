"""Celery tasks for meetings (PRD sections 45 and 81).

Routed to the ``analytics`` queue rather than ``send``: these are sweeps that
read aggregate state, and a reminder pass must never sit in front of outbound
campaign delivery -- nor be starved by it.
"""

from __future__ import annotations

import structlog
from celery import shared_task

from apps.common.tenancy import unscoped

logger = structlog.get_logger(__name__)


@shared_task(name="apps.meetings.tasks.send_meeting_reminders", bind=True, max_retries=0)
def send_meeting_reminders(self, limit: int = 200) -> dict[str, object]:
    """Send every reminder that has come due (PRD section 45).

    No automatic retry. Each reminder is a row the sender claims, so a
    failed pass leaves the row pending and the next pass picks it up -- a
    retry here would double the attempts on a provider that is already
    struggling, and the next run is five minutes away.
    """
    from apps.meetings import services

    with unscoped():
        return services.send_due_reminders(limit=limit).as_dict()


@shared_task(name="apps.meetings.tasks.close_past_meetings", bind=True, max_retries=0)
def close_past_meetings(self) -> dict[str, int]:
    """Move finished meetings into "did this happen?".

    The only status a machine writes, and deliberately the one that asserts
    nothing: a no-show and a two-hour deep dive look identical to a clock.
    It exists so a finished meeting lands in somebody's queue to be
    answered rather than sitting in ``scheduled`` looking like it is still
    coming.
    """
    from apps.meetings import services

    with unscoped():
        moved = services.mark_awaiting_outcome()

    logger.info("meetings_awaiting_outcome", moved=moved)
    return {"moved": moved}


@shared_task(name="apps.meetings.tasks.sync_calendars", bind=True, max_retries=0)
def sync_calendars(self) -> dict[str, int]:
    """Refresh busy times for every usable calendar connection.

    A provider that cannot be reached is recorded as an error on its own
    connection and skipped, rather than failing the pass: one customer's
    revoked token must not stop everybody else's availability being
    correct. The connection then reads as stale, and every slot list it
    backs says it was not checked -- which is the right failure.
    """
    from apps.meetings.models import CalendarConnection, ConnectionStatus
    from apps.meetings.providers import sync_busy

    totals = {"connections": 0, "blocks": 0, "errors": 0}
    with unscoped():
        for connection in CalendarConnection.all_objects.filter(
            status=ConnectionStatus.CONNECTED
        ).select_related("organization"):
            totals["connections"] += 1
            try:
                totals["blocks"] += sync_busy(connection=connection)
            except Exception as exc:
                totals["errors"] += 1
                logger.info(
                    "calendar_sync_failed",
                    provider=connection.provider,
                    error=f"{type(exc).__name__}: {exc}"[:200],
                )

    logger.info("calendar_sync_pass", **totals)
    return totals
