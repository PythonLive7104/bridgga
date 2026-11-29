"""Daily metric snapshots (PRD sections 47 and 81).

## A snapshot is kept because it cannot be reconstructed

Counting today's customers is a query. Counting them *as they were last
March* is not: deals get edited, opportunities close, a company is deleted.
By the time somebody asks "were we growing in Q1?", the rows that would
answer it have moved.

Same argument as 3.3h's experiment arms and ADR 0021's stage history. The
question arrives later and the data has to already exist.

## Only what was measured is stored

A metric reported as unavailable writes **no row**. A zero in this table is
a counted zero, and anything reading it may treat it as one -- which is the
whole point of having the table rather than recomputing from live rows that
no longer say what they said.

The consequence is that a gap in the series means "we could not measure this
then", and a chart has to render that as a gap rather than joining the line
across it.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.common.models import TenantOwnedModel


class MetricSnapshot(TenantOwnedModel):
    """One metric's value for one organization on one day."""

    on_date = models.DateField(_("date"), db_index=True)
    metric = models.CharField(_("metric"), max_length=64, db_index=True)

    #: A count or a percentage. Null for a money metric, which uses the pair
    #: below -- a single column cannot hold NGN and USD at once (ADR 0005).
    value = models.FloatField(_("value"), null=True, blank=True)
    amount_minor = models.BigIntegerField(_("amount"), null=True, blank=True)
    currency = models.CharField(_("currency"), max_length=3, blank=True)

    class Meta:
        verbose_name = _("metric snapshot")
        verbose_name_plural = _("metric snapshots")
        ordering = ["-on_date", "metric"]
        constraints = [
            # One row per metric per currency per day. The currency is in the
            # key because revenue in two currencies is two rows, not one row
            # with a wrong total.
            models.UniqueConstraint(
                fields=["organization", "on_date", "metric", "currency"],
                name="one_snapshot_per_metric_per_day",
            ),
            models.CheckConstraint(
                condition=Q(amount_minor__isnull=True) | ~Q(currency=""),
                name="snapshot_amount_carries_a_currency",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "metric", "on_date"], name="snapshot_series_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.metric} on {self.on_date}"

    @property
    def is_money(self) -> bool:
        return self.amount_minor is not None


def series(*, organization: Any, metric: str, since: date, until: date) -> list[dict[str, Any]]:
    """One metric over time, with gaps left as gaps.

    Days with no row are **absent** from the result rather than filled with
    zero. A missing day means the metric could not be measured then, and a
    chart that joins the line across it draws a trend nobody observed.
    """
    from apps.common.tenancy import tenant_context

    with tenant_context(organization=organization):
        rows = MetricSnapshot.objects.filter(
            metric=metric, on_date__gte=since, on_date__lte=until
        ).order_by("on_date", "currency")
        return [
            {
                "on_date": row.on_date.isoformat(),
                "value": row.value,
                "amount_minor": row.amount_minor,
                "currency": row.currency,
            }
            for row in rows
        ]


__all__ = ["MetricSnapshot", "series"]
