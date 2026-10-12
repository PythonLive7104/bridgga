"""Abuse findings and what was done about them (PRD section 64).

Section 64 lists seven things to detect and six actions to take. The actions
are not interchangeable, and the line between them is the whole design of
this module:

**Automatic: warn, rate-limit, pause a campaign.** All three are reversible.
The cost of a false positive is a delay somebody can undo in one click, and
the cost of *not* acting on a 5% complaint rate is a sending domain -- and on
a shared provider IP, somebody else's sending domain too. So these happen
without asking.

**Human only: identity verification, account review, suspension.** None of
these is reversible in the way that matters. A suspended customer has already
told their team the product broke; unsuspending them does not undo that.
These are recorded as *recommended* and a person decides.

A machine may slow a customer down. It may not end their business.

**Findings are kept after they are resolved.** The record of what tripped and
what was done about it is the only way to tell a customer why their campaign
stopped on a Tuesday, and the only way to notice that a detector is wrong
because it keeps firing on the same innocent thing.
"""

from __future__ import annotations

from typing import Any

from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.common.models import TenantOwnedModel


class AbuseKind(models.TextChoices):
    """Section 64's seven detections, as a closed list.

    "Spam behaviour" from the PRD is not here as a kind of its own: it is
    what these add up to, and a finding called "spam" would be a label with
    no evidence behind it. Each of these names something checkable instead.
    """

    #: More sent than the mailbox or the plan allows, repeatedly.
    EXCESSIVE_SENDING = "excessive_sending", _("Sending beyond the limits")
    #: Recipients marking messages as spam, above the rate providers act on.
    COMPLAINT_RATE = "complaint_rate", _("High complaint rate")
    #: Messages failing, above the rate that suggests an unverified list.
    BOUNCE_RATE = "bounce_rate", _("High bounce rate")
    #: Repeatedly attempting to contact people who opted out (section 63).
    OPT_OUT_VIOLATION = "opt_out_violation", _("Sending to people who opted out")
    #: A link whose destination is hidden or forged.
    MALICIOUS_LINK = "malicious_link", _("Suspicious link")
    #: Content that asks for credentials or impersonates somebody.
    PHISHING_CONTENT = "phishing_content", _("Phishing-like content")
    #: Signup patterns that suggest a throwaway or automated account.
    SUSPICIOUS_SIGNUP = "suspicious_signup", _("Suspicious account creation")


class Severity(models.TextChoices):
    """How bad, which decides what may be done automatically.

    Not a number. A score would invite arithmetic across incomparable things
    -- a shortened link and a 6% bounce rate are not two of the same unit --
    and would hide which action each one justifies.
    """

    #: Worth telling somebody. No action taken.
    NOTICE = "notice", _("Worth knowing")
    #: Acted on automatically, reversibly: throttled or paused.
    SERIOUS = "serious", _("Acted on automatically")
    #: A human must look. Nothing automatic goes further than a pause.
    CRITICAL = "critical", _("Needs a person")


class Action(models.TextChoices):
    """Section 64's six actions."""

    WARNED = "warned", _("Warning raised")
    THROTTLED = "throttled", _("Sending rate reduced")
    CAMPAIGN_PAUSED = "campaign_paused", _("Campaign paused")
    SENDING_PAUSED = "sending_paused", _("All sending paused")
    #: Recommended, never applied by a machine.
    VERIFICATION_REQUESTED = "verification_requested", _("Identity verification asked for")
    REVIEW_REQUESTED = "review_requested", _("Flagged for review")
    SUSPENDED = "suspended", _("Account suspended")


#: What a machine may do on its own. Everything here is reversible in one
#: click, so a false positive costs a delay rather than a relationship.
AUTOMATIC_ACTIONS = frozenset(
    {
        Action.WARNED,
        Action.THROTTLED,
        Action.CAMPAIGN_PAUSED,
        Action.SENDING_PAUSED,
        Action.REVIEW_REQUESTED,
    }
)

#: What only a person may do. Recorded as recommended when a detector thinks
#: it is warranted, and applied by somebody who looked.
HUMAN_ACTIONS = frozenset({Action.VERIFICATION_REQUESTED, Action.SUSPENDED})


class AbuseFinding(TenantOwnedModel):
    """One thing a detector found."""

    kind = models.CharField(_("kind"), max_length=24, choices=AbuseKind.choices, db_index=True)
    severity = models.CharField(
        _("severity"), max_length=10, choices=Severity.choices, default=Severity.NOTICE
    )

    #: What it is about, in words a customer can act on. Not a code.
    detail = models.CharField(_("detail"), max_length=500)
    #: What the customer should do, where there is something.
    fix = models.CharField(_("what to do"), max_length=400, blank=True)
    #: The numbers or text the finding rests on. Section 8.9: a claim about
    #: somebody's sending carries what it was measured from.
    evidence = models.JSONField(_("evidence"), default=dict, blank=True)

    #: The campaign or mailbox it concerns, where it concerns one. A finding
    #: about the organization itself has neither.
    campaign = models.ForeignKey(
        "campaigns.Campaign",
        verbose_name=_("campaign"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="abuse_findings",
    )
    mailbox = models.ForeignKey(
        "messaging.MailboxConnection",
        verbose_name=_("mailbox"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="abuse_findings",
    )

    #: Identifies the same condition across runs, so a detector that fires
    #: every five minutes produces one open finding rather than a flood.
    fingerprint = models.CharField(_("fingerprint"), max_length=64, db_index=True)
    first_seen_at = models.DateTimeField(_("first seen"), default=timezone.now)
    last_seen_at = models.DateTimeField(_("last seen"), default=timezone.now)
    times_seen = models.PositiveIntegerField(_("times seen"), default=1)

    resolved_at = models.DateTimeField(_("resolved at"), null=True, blank=True)
    #: Why it closed: the condition cleared, or somebody decided it was wrong.
    resolution = models.CharField(_("resolution"), max_length=255, blank=True)
    dismissed_by = models.ForeignKey(
        "accounts.User",
        verbose_name=_("dismissed by"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="abuse_findings_dismissed",
    )

    class Meta:
        verbose_name = _("abuse finding")
        verbose_name_plural = _("abuse findings")
        ordering = ["-last_seen_at"]
        constraints = [
            # One open finding per condition. A detector running every five
            # minutes must not create a new row each time, or the real
            # signal drowns in its own repetitions.
            models.UniqueConstraint(
                fields=["organization", "kind", "fingerprint"],
                name="one_finding_per_condition",
            )
        ]
        indexes = [
            models.Index(
                fields=["organization", "severity", "-last_seen_at"],
                name="finding_org_severity_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_kind_display()}: {self.detail[:60]}"

    @property
    def is_open(self) -> bool:
        return self.resolved_at is None

    def resolve(self, *, reason: str = "", by: Any = None) -> None:
        """Close a finding. Kept, not deleted -- see the module docstring."""
        if self.resolved_at is not None:
            return
        self.resolved_at = timezone.now()
        self.resolution = reason[:255]
        self.dismissed_by = by
        self.save(update_fields=["resolved_at", "resolution", "dismissed_by", "updated_at"])


class EnforcementAction(TenantOwnedModel):
    """One thing done about a finding, and by whom."""

    finding = models.ForeignKey(
        AbuseFinding,
        verbose_name=_("finding"),
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="actions",
    )
    action = models.CharField(_("action"), max_length=24, choices=Action.choices)
    reason = models.CharField(_("reason"), max_length=500)

    #: Null means a machine did it. The distinction is the point: a customer
    #: asking "who stopped my campaign?" deserves either a name or "we did,
    #: automatically, because of this".
    applied_by = models.ForeignKey(
        "accounts.User",
        verbose_name=_("applied by"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="enforcement_actions",
    )
    applied_at = models.DateTimeField(_("applied at"), default=timezone.now, db_index=True)

    reverted_at = models.DateTimeField(_("reverted at"), null=True, blank=True)
    reverted_by = models.ForeignKey(
        "accounts.User",
        verbose_name=_("reverted by"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="enforcement_actions_reverted",
    )

    class Meta:
        verbose_name = _("enforcement action")
        verbose_name_plural = _("enforcement actions")
        ordering = ["-applied_at"]
        indexes = [
            models.Index(
                fields=["organization", "action", "-applied_at"],
                name="enforcement_org_action_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_action_display()}: {self.reason[:60]}"

    @property
    def was_automatic(self) -> bool:
        return self.applied_by_id is None

    @property
    def is_active(self) -> bool:
        return self.reverted_at is None


__all__ = [
    "AUTOMATIC_ACTIONS",
    "HUMAN_ACTIONS",
    "AbuseFinding",
    "AbuseKind",
    "Action",
    "EnforcementAction",
    "Severity",
]
