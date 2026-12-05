"""Export and deletion (PRD sections 120-122).

## The receipt outlives the thing it is a receipt for

Deleting an organization deletes the rows that say it asked to be deleted.
``DeletionReceipt`` is deliberately **not** tenant-owned, so it is the one
record that survives: who asked, when, and how many rows of each kind were
removed. It holds counts, never content. It is the "minimum legally required
record" of section 121 and nothing more.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.common.models import BaseModel, TenantOwnedModel


class ExportStatus(models.TextChoices):
    QUEUED = "queued", _("Queued")
    RUNNING = "running", _("Running")
    READY = "ready", _("Ready")
    FAILED = "failed", _("Failed")
    EXPIRED = "expired", _("Expired")


class DataExport(TenantOwnedModel):
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    status = models.CharField(
        _("status"), max_length=10, choices=ExportStatus.choices, default=ExportStatus.QUEUED
    )
    storage_key = models.CharField(_("file"), max_length=300, blank=True)
    size_bytes = models.BigIntegerField(_("size"), default=0)
    #: Rows exported per table. Shown to the customer so an empty file is not
    #: mistaken for a failed one.
    counts = models.JSONField(_("rows exported"), default=dict, blank=True)
    error = models.CharField(_("error"), max_length=300, blank=True)
    completed_at = models.DateTimeField(_("completed at"), null=True, blank=True)
    expires_at = models.DateTimeField(_("expires at"), null=True, blank=True)

    class Meta:
        verbose_name = _("data export")
        verbose_name_plural = _("data exports")
        ordering = ["-created_at", "-id"]


class DeletionStatus(models.TextChoices):
    PENDING = "pending", _("Scheduled")
    CANCELLED = "cancelled", _("Cancelled")
    FAILED = "failed", _("Failed")


class DeletionRequest(TenantOwnedModel):
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    requested_by_email = models.EmailField(_("requested by"), blank=True)
    status = models.CharField(
        _("status"), max_length=10, choices=DeletionStatus.choices, default=DeletionStatus.PENDING
    )
    execute_after = models.DateTimeField(_("delete on or after"))
    cancelled_at = models.DateTimeField(_("cancelled at"), null=True, blank=True)
    error = models.CharField(_("error"), max_length=300, blank=True)

    class Meta:
        verbose_name = _("deletion request")
        verbose_name_plural = _("deletion requests")
        ordering = ["-created_at", "-id"]
        constraints = [
            # One live request per organization: two would race, and the
            # second would report a deletion that had already happened.
            models.UniqueConstraint(
                fields=["organization"],
                condition=Q(status="pending"),
                name="one_pending_deletion_per_organization",
            ),
        ]


class DeletionReceipt(BaseModel):
    """What survives a deletion. Counts and dates; never content."""

    organization_public_id = models.UUIDField(_("organization"), db_index=True)
    organization_name = models.CharField(_("name"), max_length=200)
    requested_by_email = models.EmailField(_("requested by"), blank=True)
    requested_at = models.DateTimeField(_("requested at"))
    completed_at = models.DateTimeField(_("completed at"))
    row_counts = models.JSONField(_("rows deleted"), default=dict)
    #: Who was billed and what they paid. Tax and accounting law generally
    #: require this to outlive the customer, so it is the one place payment
    #: facts survive a deletion. Receipt numbers, dates, amounts and the billing
    #: identity; no card details, no customer content.
    billing_records = models.JSONField(_("billing records kept"), default=dict, blank=True)
    retained = models.TextField(_("what was kept"), blank=True)

    class Meta:
        verbose_name = _("deletion receipt")
        verbose_name_plural = _("deletion receipts")
        ordering = ["-completed_at"]
