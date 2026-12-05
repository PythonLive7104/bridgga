"""A growth advisor report (PRD section 48).

Kept, not recomputed, because advice is only useful if it can be looked at again
later: what did it say, on what numbers, and did the numbers change since? The
facts it was built from are stored beside it for exactly that reason.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.common.models import TenantOwnedModel


class AdvisorReport(TenantOwnedModel):
    asked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    #: ``setup`` before anything has been sent (there is no result to diagnose),
    #: ``performance`` after.
    mode = models.CharField(_("mode"), max_length=16)
    #: A hash of the evidence. The same hash means nothing has changed, so
    #: asking again returns this report instead of paying for the same answer.
    evidence_hash = models.CharField(_("evidence hash"), max_length=64, db_index=True)

    facts = models.JSONField(_("facts"), default=dict)
    findings = models.JSONField(_("findings"), default=list)
    #: Where there was too little data to say anything, and how much is needed.
    insufficient = models.JSONField(_("too little data"), default=list)
    #: What this advisor does not look at, and why.
    not_assessed = models.JSONField(_("not assessed"), default=list)

    summary = models.TextField(_("summary"), blank=True)
    recommendations = models.JSONField(_("recommendations"), default=list)

    #: Whether a model wrote any of the wording. The findings never come from one.
    ai_used = models.BooleanField(_("AI used"), default=False)
    prompt_pin = models.CharField(_("prompt"), max_length=100, blank=True)
    #: Why the AI part was skipped or discarded, when it was.
    ai_note = models.CharField(_("AI note"), max_length=300, blank=True)

    class Meta:
        verbose_name = _("advisor report")
        verbose_name_plural = _("advisor reports")
        ordering = ["-created_at", "-id"]
