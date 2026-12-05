"""Renewals and lapses, on the clock (PRD section 67)."""

from __future__ import annotations

from celery import shared_task


@shared_task(name="apps.billing.tasks.renew_due", bind=True, max_retries=0)
def renew_due(self) -> dict[str, int]:
    from apps.billing import payments

    return payments.renew_due()
