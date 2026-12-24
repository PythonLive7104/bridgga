"""The organization export (PRD section 122).

## An allow-list, with every omission explained

A generic "dump every table" would ship encrypted mailbox credentials, other
people's IP addresses and the full text of every AI prompt. So what is exported
is **named**: ``EXPORTED`` lists what the customer gets, ``EXCLUDED`` lists
what they do not and *why*. A test fails when a new tenant model is in neither,
so adding a model forces somebody to decide, rather than the export quietly
omitting it for a year.

Fields whose names say secret, token, password, credential or encrypted are
removed from every model regardless, and a test checks no exported key matches.

## Foreign keys become public ids

An internal integer key means nothing outside this database. A relation is
written as the related row's ``public_id`` (or a user's email), so the files
can be joined to each other.
"""

from __future__ import annotations

import json
import re
import tempfile
import zipfile
from datetime import timedelta
from typing import Any

import structlog
from django.core.files import File
from django.core.files.storage import default_storage
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models
from django.utils import timezone

from apps.common.managers import tenant_model_classes
from apps.common.tenancy import unscoped

logger = structlog.get_logger(__name__)

EXPORT_LIFETIME = timedelta(days=7)

SECRET_FIELD = re.compile(r"secret|token|password|credential|encrypted", re.IGNORECASE)

EXPORTED: frozenset[str] = frozenset(
    {
        # Who and what you sell to
        "companies.Company",
        "companies.CompanyTechnology",
        "companies.CompanyEvent",
        "companies.LeadSignal",
        "companies.SavedSearch",
        "contacts.Person",
        "leads.Lead",
        "leads.LeadSource",
        "leads.ScoringProfile",
        "leads.ImportJob",
        "leads.DiscoveryRun",
        "leads.NeedSearch",
        # Campaigns and conversations
        "campaigns.Campaign",
        "campaigns.Enrollment",
        "campaigns.Message",
        "campaigns.Offer",
        "campaigns.Segment",
        "campaigns.SequenceStep",
        "campaigns.Variant",
        "messaging.Conversation",
        "messaging.InboundMessage",
        "messaging.MessageEvent",
        "messaging.MailboxConnection",  # settings only: secret fields are stripped
        # Selling
        "pipeline.Pipeline",
        "pipeline.Stage",
        "pipeline.Opportunity",
        "pipeline.StageChange",
        "pipeline.Task",
        "meetings.BookingLink",
        "meetings.Meeting",
        "meetings.BusyBlock",
        # Money
        "revenue.Customer",
        "revenue.Deal",
        "revenue.RevenueEvent",
        "billing.Subscription",
        "billing.CreditEntry",
        "billing.UsageRecord",
        "billing.BillingProfile",
        "advisor.AdvisorReport",
        "billing.Payment",
        # What the product learned about the business, and its settings
        "intelligence.CompanyProfile",
        "intelligence.ICP",
        "intelligence.MarketRecommendation",
        "intelligence.ProspectResearch",
        "intelligence.WebsiteSnapshot",
        "analytics.MetricSnapshot",
        "organizations.Workspace",
        "organizations.Membership",
        # Compliance records the customer is entitled to hold
        "compliance.SuppressionEntry",
        "compliance.ConsentRecord",
    }
)

EXCLUDED: dict[str, str] = {
    "ai.AIJob": "Operational log holding full prompts and model output; kept for cost accounting.",
    "audit.AuditLog": "Security evidence. It records other people's IP addresses and devices.",
    "compliance.AbuseFinding": "Internal trust-and-safety record.",
    "compliance.EnforcementAction": "Internal trust-and-safety record.",
    "meetings.CalendarConnection": "Holds an access credential and nothing worth keeping.",
    "meetings.MeetingReminder": "A queue of reminder emails, not a record.",
    "notifications.Notification": "A transient pointer to something already in the export.",
    "notifications.NotificationPreference": "Per-person display settings.",
    "organizations.Invitation": "Holds a single-use sign-up token.",
    "datarights.DataExport": "The export files themselves; a copy of a copy.",
    "datarights.DeletionRequest": "Bookkeeping for the deletion process, not your data.",
}


def _label(model: type[models.Model]) -> str:
    return model._meta.label


def uncovered_models() -> list[str]:
    """Tenant models the export neither includes nor explains. Must be empty."""
    labels = {_label(m) for m in tenant_model_classes()}
    return sorted(labels - EXPORTED - set(EXCLUDED))


def _exported_fields(model: type[models.Model]) -> list[models.Field]:
    return [
        f
        for f in model._meta.concrete_fields
        if f.name not in {"id", "organization"} and not SECRET_FIELD.search(f.name)
    ]


def exported_field_names(model: type[models.Model]) -> list[str]:
    return [f.name for f in _exported_fields(model)]


def _value(obj: Any, field: models.Field) -> Any:
    if isinstance(field, models.ForeignKey):
        related = getattr(obj, field.name, None)
        if related is None:
            return None
        for attr in ("public_id", "email"):
            if hasattr(related, attr):
                return str(getattr(related, attr))
        return str(related.pk)
    if isinstance(field, models.FileField):
        # The name only. The uploaded file itself is not packed into the ZIP.
        return field.value_from_object(obj).name or ""
    return field.value_from_object(obj)


def _rows(model: type[models.Model], organization: Any):
    fields = _exported_fields(model)
    fks = [f.name for f in fields if isinstance(f, models.ForeignKey)]
    qs = model.all_objects.filter(organization=organization).order_by("pk")
    if fks:
        qs = qs.select_related(*fks)
    for obj in qs.iterator(chunk_size=500):
        yield {f.name: _value(obj, f) for f in fields}


def _write_model(zf: zipfile.ZipFile, model: type[models.Model], organization: Any) -> int:
    """Stream one model as a JSON array, so memory does not grow with the table."""
    count = 0
    with zf.open(f"data/{_label(model)}.json", "w") as out:
        out.write(b"[")
        for row in _rows(model, organization):
            if count:
                out.write(b",\n")
            out.write(json.dumps(row, cls=DjangoJSONEncoder).encode())
            count += 1
        out.write(b"]")
    return count


README = """Bridgga data export

One JSON file per kind of record, under data/. Relations are written as the
related record's public id (or a person's email), so files can be joined.

manifest.json lists how many records of each kind are included, and which
kinds are not included and why.

Secrets (passwords, API keys, tokens) are never exported.
Uploaded files (for example an imported spreadsheet) are listed by name; the
files themselves are not included.
"""


def build(*, organization: Any, export: Any) -> Any:
    """Write the ZIP and record where it went. Raises on failure; the caller records it."""
    from apps.datarights.models import ExportStatus

    models_to_export = sorted(
        (m for m in tenant_model_classes() if _label(m) in EXPORTED), key=_label
    )
    counts: dict[str, int] = {}

    with tempfile.TemporaryFile() as tmp:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf, unscoped():
            for model in models_to_export:
                counts[_label(model)] = _write_model(zf, model, organization)
            zf.writestr(
                "manifest.json",
                json.dumps(
                    {
                        "organization": organization.name,
                        "generated_at": timezone.now().isoformat(),
                        "counts": counts,
                        "not_included": EXCLUDED,
                    },
                    indent=2,
                ),
            )
            zf.writestr("README.txt", README)
        size = tmp.seek(0, 2)
        tmp.seek(0)
        key = default_storage.save(
            f"exports/{organization.public_id}/{export.public_id}.zip", File(tmp)
        )

    export.storage_key = key
    export.size_bytes = size
    export.counts = counts
    export.status = ExportStatus.READY
    export.completed_at = timezone.now()
    export.expires_at = export.completed_at + EXPORT_LIFETIME
    export.error = ""
    export.save()
    return export


def remove_file(export: Any) -> None:
    if export.storage_key:
        try:
            default_storage.delete(export.storage_key)
        except Exception as exc:
            logger.warning("export_file_delete_failed", error=type(exc).__name__)
