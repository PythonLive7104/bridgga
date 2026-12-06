"""Running a discovery: ICP in, leads out (PRD sections 29, 61, 84).

Everything a provider returns is untrusted. It goes through the same
``validate_row`` and the same company, person and lead services as an
uploaded file, so a discovered company and an imported one deduplicate the
same way and carry the same provenance.
"""

from __future__ import annotations

from typing import Any

import structlog
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.common.tenancy import tenant_context
from apps.companies import services as company_services
from apps.leads import services as lead_services
from apps.leads.discovery.base import Candidate, Criteria, ProviderError
from apps.leads.discovery.registry import get_provider
from apps.leads.import_pipeline import RowSkipped, validate_row
from apps.leads.models import DiscoveryRun, DiscoveryStatus, SourceKind

logger = structlog.get_logger(__name__)


class DiscoveryUnavailable(Exception):
    """Discovery cannot run, and why. The message is shown to the customer."""


def status() -> dict[str, Any]:
    """What the screen needs to know before offering the button."""
    provider = get_provider()
    if provider is None:
        return {"available": False, "reason": "No prospect data provider is connected."}
    if provider.is_sample and not settings.PROSPECT_ALLOW_SAMPLE:
        return {"available": False, "reason": "Only sample data is configured, and it is off."}
    return {
        "available": True,
        "provider": provider.label,
        "is_sample": provider.is_sample,
        "max_per_run": settings.DISCOVERY_MAX_PER_RUN,
    }


def _used_today(organization: Any) -> int:
    since = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
    with tenant_context(organization=organization):
        rows = DiscoveryRun.objects.filter(organization=organization, created_at__gte=since)
        return sum(r.returned for r in rows)


def criteria_for(icp: Any, limit: int) -> Criteria:
    return Criteria(
        industries=tuple(icp.industries or ()),
        countries=tuple(c.upper() for c in (icp.countries or ())),
        employee_range=icp.employee_range or "",
        technologies=tuple(icp.technologies or ()),
        limit=limit,
    )


def run(*, organization: Any, icp: Any, user: Any, limit: int | None = None) -> DiscoveryRun:
    provider = get_provider()
    info = status()
    if provider is None or not info["available"]:
        raise DiscoveryUnavailable(info["reason"])
    if not (provider.usage_license or "").strip():
        # Section 61: a provider with no stated licence is not usable.
        raise DiscoveryUnavailable("The data provider has no usage licence on record.")
    if not (icp.industries or icp.countries):
        raise DiscoveryUnavailable(
            "This ICP names no industry or country, so a search would return anything. "
            "Fill in at least one."
        )

    cap = settings.DISCOVERY_MAX_PER_RUN
    wanted = min(max(1, limit or cap), cap)
    remaining = settings.DISCOVERY_DAILY_LIMIT - _used_today(organization)
    if remaining <= 0:
        raise DiscoveryUnavailable("Today's discovery limit has been reached. Try again tomorrow.")
    wanted = min(wanted, remaining)

    source = lead_services.get_or_create_source(
        organization=organization,
        name=f"Discovery: {provider.label}"[:150],
        kind=SourceKind.PROVIDER,
        usage_license=provider.usage_license[:200],
        notes="Sample data. Not real companies." if provider.is_sample else "",
    )

    with tenant_context(organization=organization):
        record = DiscoveryRun.objects.create(
            organization=organization,
            icp=icp,
            provider=provider.key,
            is_sample=provider.is_sample,
            requested=wanted,
            requested_by=user,
        )

    try:
        found = provider.search(criteria_for(icp, wanted))
    except ProviderError as exc:
        return _fail(record, str(exc))
    except Exception as exc:
        logger.exception("discovery_provider_failed", provider=provider.key)
        return _fail(record, f"The provider failed: {exc}")

    # A provider may return more than asked. The cap is ours to enforce.
    found = list(found)[:wanted]
    record.returned = len(found)

    for candidate in found:
        try:
            _store(organization=organization, icp=icp, source=source, record=record, c=candidate)
        except RowSkipped:
            record.rejected += 1
        except Exception as exc:  # one bad candidate must not end the run
            record.rejected += 1
            logger.warning("discovery_candidate_failed", error=str(exc)[:200])

    with tenant_context(organization=organization):
        record.status = DiscoveryStatus.COMPLETED
        record.save()
    return record


@transaction.atomic
def _store(*, organization: Any, icp: Any, source: Any, record: DiscoveryRun, c: Candidate) -> None:
    values, _ = validate_row(
        {
            k: v
            for k, v in {
                "company": c.company,
                "website": c.website,
                "industry": c.industry,
                "country": c.country,
                "city": c.city,
                "employee_range": c.employee_range,
            }.items()
            if v
        }
    )
    company, created = company_services.upsert_company(
        organization=organization,
        source=f"discovery:{record.provider}"[:100],
        source_url=c.source_url,
        website=values.get("website", ""),
        usage_license=source.usage_license,
        name=values.get("company") or values.get("website", ""),
        industry=values.get("industry", ""),
        country=values.get("country", ""),
        city=values.get("city", ""),
        employee_range=values.get("employee_range", ""),
    )
    lead_services.create_lead(organization=organization, company=company, source=source, icp=icp)
    if created:
        record.added += 1
    else:
        record.already_known += 1


def _fail(record: DiscoveryRun, reason: str) -> DiscoveryRun:
    with tenant_context(organization=record.organization):
        record.status = DiscoveryStatus.FAILED
        record.error_message = reason[:500]
        record.save()
    return record
