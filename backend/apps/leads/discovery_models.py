"""A record of each discovery run (PRD sections 29, 61)."""

from __future__ import annotations

from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.common.models import TenantOwnedModel


class DiscoveryStatus(models.TextChoices):
    COMPLETED = "completed", _("Completed")
    FAILED = "failed", _("Failed")


class DiscoveryRun(TenantOwnedModel):
    """One search of an external provider for one ICP.

    Kept because discovery costs something and returns data under a licence:
    "how many companies did we take from this provider, when, and for whom" has
    to be a query. It is also what the daily limit counts.
    """

    icp = models.ForeignKey(
        "intelligence.ICP",
        on_delete=models.SET_NULL,
        null=True,
        related_name="discovery_runs",
        verbose_name=_("ICP"),
    )
    provider = models.CharField(_("provider"), max_length=100)
    is_sample = models.BooleanField(_("sample data"), default=False)
    status = models.CharField(
        _("status"),
        max_length=12,
        choices=DiscoveryStatus.choices,
        default=DiscoveryStatus.COMPLETED,
    )
    requested = models.PositiveIntegerField(_("requested"), default=0)
    returned = models.PositiveIntegerField(_("returned"), default=0)
    #: Companies the workspace did not have before.
    added = models.PositiveIntegerField(_("added"), default=0)
    #: Companies it already had; enriched, not duplicated.
    already_known = models.PositiveIntegerField(_("already known"), default=0)
    rejected = models.PositiveIntegerField(_("rejected"), default=0)
    error_message = models.CharField(_("error"), max_length=500, blank=True)
    requested_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="discovery_runs",
        verbose_name=_("requested by"),
    )

    class Meta:
        verbose_name = _("discovery run")
        verbose_name_plural = _("discovery runs")
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["organization", "created_at"], name="disc_org_created_idx")]

    def __str__(self) -> str:
        return f"{self.provider} ({self.status})"
