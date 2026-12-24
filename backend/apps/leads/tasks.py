"""Celery tasks for lead imports.

Routed to the ``enrich`` queue (see CELERY_TASK_ROUTES). An import of tens of
thousands of rows is minutes of work, which is far longer than a request can
be held open, and it must not sit in front of outbound message delivery.
"""

from __future__ import annotations

import structlog
from celery import shared_task

from apps.common.tenancy import unscoped

logger = structlog.get_logger(__name__)


@shared_task(
    name="apps.leads.tasks.run_import_job",
    bind=True,
    # No automatic retry. The pipeline records row failures itself and is not
    # idempotent in a way that makes a blind re-run safe: a second attempt
    # would re-count every row it already imported.
    max_retries=0,
)
def run_import_job(self, job_id: int) -> str | None:
    from apps.leads.import_models import ImportJob
    from apps.leads.import_pipeline import run_import

    with unscoped():
        job = (
            ImportJob.all_objects.select_related("organization", "source", "icp")
            .filter(pk=job_id)
            .first()
        )

    if job is None:
        logger.warning("import_task_unknown_job", job_id=job_id)
        return None

    run_import(job=job)
    return str(job.public_id)


@shared_task(name="apps.leads.tasks.score_company_leads", bind=True, max_retries=1)
def score_company_leads(self, company_id: int) -> int:
    """Rescore every lead for one company.

    Queued after signal detection, because a score that does not move when its
    evidence moves is worse than no score: it looks current and is not. The
    same company can be a lead under two ICPs, so this scores all of them.
    """
    from apps.leads.models import Lead
    from apps.leads.scoring import score_lead

    with unscoped():
        leads = list(
            Lead.all_objects.select_related("company", "icp", "organization").filter(
                company_id=company_id
            )
        )

    for lead in leads:
        score_lead(lead)
    return len(leads)


@shared_task(name="apps.leads.tasks.score_organization_leads", bind=True, max_retries=1)
def score_organization_leads(self, organization_id: int, limit: int = 1_000) -> int:
    """Rescore an organization's leads after a weighting change.

    One task rather than a fan-out: scoring is pure database reads, so the
    per-lead overhead of a message would cost more than the work itself.
    """
    from apps.leads.scoring import score_organization_leads as rescore
    from apps.organizations.models import Organization

    with unscoped():
        organization = Organization.objects.filter(pk=organization_id).first()

    if organization is None:
        logger.warning("scoring_task_unknown_organization", organization_id=organization_id)
        return 0

    count = rescore(organization=organization, limit=limit)
    logger.info("organization_leads_scored", organization_id=organization_id, leads=count)
    return count


@shared_task(
    name="apps.leads.tasks.run_need_search",
    bind=True,
    # No automatic retry: every attempt is a paid search.
    max_retries=0,
)
def run_need_search(self, search_id: int, language: str = "en") -> None:
    from apps.leads import needs
    from apps.leads.models import NeedSearch, NeedSearchStatus

    with unscoped():
        record = (
            NeedSearch.all_objects.select_related("organization", "requested_by")
            .filter(pk=search_id, status=NeedSearchStatus.PENDING)
            .first()
        )
    if record is None:
        logger.warning("need_search_unknown", search_id=search_id)
        return
    needs.run(organization=record.organization, record=record, language=language)
