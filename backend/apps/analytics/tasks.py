"""The daily snapshot (PRD sections 47 and 81).

One pass per organization per day. Idempotent on
``(organization, date, metric, currency)``, so running it twice is a no-op
and a missed day can be filled by running it with that date.

**A metric with no source writes no row.** A zero in ``MetricSnapshot`` is a
counted zero and anything reading the table may treat it as one. The cost of
that rule is gaps in a series; the cost of breaking it is a chart that shows
a customer flatlining at zero through the months before the product could
measure them.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import structlog
from celery import shared_task
from django.utils import timezone

from apps.common.tenancy import tenant_context, unscoped

logger = structlog.get_logger(__name__)


def snapshot(*, organization: Any, on: date | None = None) -> dict[str, int]:
    """Record today's measurable metrics for one organization."""
    from apps.analytics import metrics as metrics_module
    from apps.analytics.models import MetricSnapshot

    on = on or timezone.localdate()
    collected = metrics_module.collect(organization=organization)

    written = 0
    skipped = 0
    with tenant_context(organization=organization):
        for metric in collected.metrics:
            if not metric.is_known:
                # No source. Writing a zero here would turn "we could not
                # measure this" into "it was zero" for ever.
                skipped += 1
                continue

            if metric.amounts:
                for amount in metric.amounts:
                    MetricSnapshot.objects.update_or_create(
                        organization=organization,
                        on_date=on,
                        metric=metric.key,
                        currency=amount["currency"],
                        defaults={"amount_minor": amount["minor"], "value": None},
                    )
                    written += 1
            elif metric.value is not None:
                MetricSnapshot.objects.update_or_create(
                    organization=organization,
                    on_date=on,
                    metric=metric.key,
                    currency="",
                    defaults={"value": float(metric.value), "amount_minor": None},
                )
                written += 1
            else:
                skipped += 1

    return {"written": written, "skipped": skipped}


@shared_task(name="apps.analytics.tasks.snapshot_all", bind=True, max_retries=0)
def snapshot_all(self) -> dict[str, int]:
    """Snapshot every organization.

    One organization failing must not stop the rest: a day missing from one
    customer's series is a gap, and a day missing from everybody's is an
    outage nobody notices until somebody opens a chart next quarter.
    """
    from apps.organizations.models import Organization

    totals = {"organizations": 0, "written": 0, "skipped": 0, "errors": 0}
    with unscoped():
        for organization in Organization.objects.all():
            totals["organizations"] += 1
            try:
                result = snapshot(organization=organization)
            except Exception as exc:
                totals["errors"] += 1
                logger.warning(
                    "snapshot_failed",
                    organization_id=str(organization.public_id),
                    error=f"{type(exc).__name__}: {exc}"[:200],
                )
                continue
            totals["written"] += result["written"]
            totals["skipped"] += result["skipped"]

    logger.info("analytics_snapshot_pass", **totals)
    return totals
