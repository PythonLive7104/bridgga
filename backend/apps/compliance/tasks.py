"""Scheduled abuse checks (PRD sections 64 and 81).

Routed to the ``analytics`` queue rather than ``send``: a sweep reads
aggregate counts and must never sit in front of outbound delivery, and
equally must not be starved by it.

Run often enough that a complaint spike is caught within the hour, and
cheaply enough that running it often costs nothing -- every detector is a
``COUNT`` over indexed columns.
"""

from __future__ import annotations

import structlog
from celery import shared_task

from apps.common.tenancy import unscoped

logger = structlog.get_logger(__name__)


@shared_task(name="apps.compliance.tasks.sweep_organization", bind=True, max_retries=0)
def sweep_organization(self, organization_id: int) -> dict[str, object]:
    """Check one organization's sending for the conditions in section 64."""
    from apps.compliance import abuse
    from apps.organizations.models import Organization

    with unscoped():
        organization = Organization.objects.filter(pk=organization_id).first()
        if organization is None:
            logger.warning("abuse_sweep_unknown_org", organization_id=organization_id)
            return {"error": "unknown organization"}
        return abuse.sweep(organization=organization).as_dict()


@shared_task(name="apps.compliance.tasks.sweep_all", bind=True, max_retries=0)
def sweep_all(self) -> dict[str, object]:
    """Check every organization that has sent anything.

    Skips the ones that have not: a workspace with no mailbox cannot have a
    complaint rate, and sweeping it would produce nothing but load.

    One failure does not stop the pass. An organization whose sweep raises is
    logged and the rest are still checked -- otherwise one bad row protects
    every customer after it from being checked at all.
    """
    from apps.compliance import abuse
    from apps.messaging.models import MailboxConnection
    from apps.organizations.models import Organization

    totals: dict[str, int] = {"organizations": 0, "opened": 0, "actions": 0, "errors": 0}

    with unscoped():
        sending = MailboxConnection.all_objects.values_list("organization_id", flat=True).distinct()
        for organization in Organization.objects.filter(pk__in=list(sending)):
            totals["organizations"] += 1
            try:
                report = abuse.sweep(organization=organization)
            except Exception as exc:
                totals["errors"] += 1
                logger.exception(
                    "abuse_sweep_failed",
                    organization_id=str(organization.public_id),
                    error=str(exc)[:200],
                )
                continue
            totals["opened"] += report.opened
            totals["actions"] += len(report.actions)

    logger.info("abuse_sweep_pass", **totals)
    return totals


__all__ = ["sweep_all", "sweep_organization"]
