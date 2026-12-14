"""In-app notifications and who wants which ones (PRD section 73).

## A notification is a pointer, not a record of truth

It says "something happened, go look". The reply, the meeting and the deal are
the truth and live in their own tables; a notification only carries enough text
to be worth opening and a link to where the real thing is. Nothing here is read
by analytics.

## Per person, not per workspace

Two people on one team want different things. Preferences belong to the user
within an organization, and every notification row is addressed to one person,
so "read" means *that person* has read it.

## Only what is wired is offered

The PRD lists eight events. Six have an emitter in the code. Campaign
completion has no campaign-level "completed" transition (completion happens
per enrollment), and credits-low has no consumption site until real billing
exists (Phase 4.8). Offering a switch for something that can never fire would
be a setting that lies, so those two are not kinds yet.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.common.models import TenantOwnedModel


class Kind(models.TextChoices):
    HOT_LEAD = "hot_lead", _("A hot lead")
    REPLY = "reply", _("A reply")
    MEETING = "meeting", _("A meeting was booked")
    OPPORTUNITY = "opportunity", _("A deal was won")
    CAMPAIGN_PAUSED = "campaign_paused", _("A campaign was paused")
    INTEGRATION_ERROR = "integration_error", _("An integration needs attention")
    BILLING = "billing", _("A billing problem")


#: Email is on by default only where waiting costs something. A reply email per
#: reply trains people to filter the sender, after which the one that mattered
#: is filtered too.
DEFAULT_EMAIL: dict[str, bool] = {
    Kind.HOT_LEAD: True,
    Kind.REPLY: False,
    Kind.MEETING: True,
    Kind.OPPORTUNITY: False,
    Kind.CAMPAIGN_PAUSED: True,
    Kind.INTEGRATION_ERROR: True,
    Kind.BILLING: True,
}


class Notification(TenantOwnedModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications"
    )
    kind = models.CharField(_("kind"), max_length=32, choices=Kind.choices)
    title = models.CharField(_("title"), max_length=200)
    body = models.TextField(_("body"), blank=True)
    #: An in-app path such as ``/meetings``. Never an absolute URL: it is joined
    #: to the frontend address when emailed, so it cannot point off-site.
    link = models.CharField(_("link"), max_length=255, blank=True)
    #: Which sentence this is, and the values in it. The wording is built from
    #: these when read, in the reader's language; ``title`` and ``body`` hold
    #: the English version as a fallback. See ``messages.py``.
    code = models.CharField(_("message code"), max_length=48, blank=True)
    params = models.JSONField(_("message values"), default=dict, blank=True)
    #: One notification per person per event. Retrying the code that emits (a
    #: re-run classifier, a re-delivered webhook) must not ring twice.
    dedupe_key = models.CharField(_("dedupe key"), max_length=160, blank=True)
    #: False for a person who chose email only. The row still exists to carry
    #: the message to the email task, but it must not show in their bell.
    in_app = models.BooleanField(_("shown in the app"), default=True)
    read_at = models.DateTimeField(_("read at"), null=True, blank=True)
    emailed_at = models.DateTimeField(_("emailed at"), null=True, blank=True)

    class Meta:
        verbose_name = _("notification")
        verbose_name_plural = _("notifications")
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "dedupe_key"],
                condition=~Q(dedupe_key=""),
                name="one_notification_per_event_per_user",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "read_at", "-created_at"], name="notification_inbox_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.kind}: {self.title}"


class NotificationPreference(TenantOwnedModel):
    """One person's choice for one kind. No row means the defaults."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notification_preferences"
    )
    kind = models.CharField(_("kind"), max_length=32, choices=Kind.choices)
    in_app = models.BooleanField(_("in-app"), default=True)
    email = models.BooleanField(_("email"), default=False)

    class Meta:
        verbose_name = _("notification preference")
        verbose_name_plural = _("notification preferences")
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "user", "kind"], name="one_preference_per_kind"
            ),
        ]
