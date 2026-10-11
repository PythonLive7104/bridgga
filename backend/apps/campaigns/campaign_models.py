"""Campaigns and their sequences (PRD section 36).

A campaign is a decision, not a send. It names who is being approached, from
which mailboxes, with what sequence, under whose approval -- and then the
scheduler in ``scheduler.py`` works out what actually goes out today, within
the limits section 39 put on each mailbox.

**Launch is explicitly human-approved** (section 8.4). The transition into
``running`` records who did it. ``approval_mode`` then decides how much
further sign-off each individual message needs, which is section 36's field
and Phase 3.4's behaviour.

**A sequence step cannot be deleted while messages are planned against it.**
Editing step three of a running campaign after its messages have been written
and approved is how the wrong thing gets sent to four hundred people. The
planned messages have to be cancelled first, which is a visible act rather
than a silent consequence -- see ``Message.step`` in ``message_models``.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.common.models import TenantOwnedModel


class CampaignStatus(models.TextChoices):
    DRAFT = "draft", _("Draft")
    #: Approved and waiting for ``starts_at``.
    SCHEDULED = "scheduled", _("Scheduled")
    RUNNING = "running", _("Running")
    #: By a human, or by the abuse thresholds in section 64.
    PAUSED = "paused", _("Paused")
    #: Everybody enrolled reached the end of the sequence.
    COMPLETED = "completed", _("Completed")
    #: Ended early by a human.
    STOPPED = "stopped", _("Stopped")


#: The statuses in which the scheduler will send. Everything else is a
#: deliberate stop. The scheduler reads this set rather than testing for the
#: two or three statuses somebody remembered at the time.
SENDABLE_STATUSES = frozenset({CampaignStatus.RUNNING})

#: Statuses a campaign can be launched or resumed from.
LAUNCHABLE_STATUSES = frozenset(
    {CampaignStatus.DRAFT, CampaignStatus.SCHEDULED, CampaignStatus.PAUSED}
)

#: Statuses from which a campaign will never send again.
FINISHED_STATUSES = frozenset({CampaignStatus.COMPLETED, CampaignStatus.STOPPED})


class ApprovalMode(models.TextChoices):
    """How much sign-off each message needs once the campaign is launched.

    All three sit *behind* an approved launch -- section 8.4 does not offer a
    mode in which nobody approved anything.
    """

    #: Every message is reviewed before it goes.
    MANUAL = "manual", _("Approve every message")
    #: The first few are reviewed, and the rest follow once the customer has
    #: seen what the personalisation actually produces.
    REVIEW_FIRST = "review_first", _("Approve the first few")
    #: The launch was the approval.
    AUTOMATIC = "automatic", _("Send automatically")


class PersonalizeMode(models.TextChoices):
    """How much of a sequence gets written per person (section 38).

    This is a cost control as much as a quality one. Personalisation is one
    paid model call *per message*, not per prospect, so a three-step sequence
    to four hundred people is twelve hundred calls -- the highest-volume spend
    in the product by a wide margin.

    ``FIRST_STEP`` is the default because that is where the money earns its
    keep. The opening message has to survive a stranger's two-second
    judgement; a follow-up is read in the context of the first and works
    better when it is short and plainly a nudge. Personalising every step
    triples the bill to improve the message that matters least.
    """

    NONE = "none", _("Use the template as written")
    FIRST_STEP = "first_step", _("Personalise the first message only")
    EVERY_STEP = "every_step", _("Personalise every message")


class Channel(models.TextChoices):
    EMAIL = "email", _("Email")
    #: Section 40, gated on template approval. Present so that a campaign's
    #: channel is a recorded field rather than an assumption.
    WHATSAPP = "whatsapp", _("WhatsApp")


class Campaign(TenantOwnedModel):
    """One outreach programme (section 36)."""

    name = models.CharField(_("name"), max_length=200)
    status = models.CharField(
        _("status"), max_length=12, choices=CampaignStatus.choices, default=CampaignStatus.DRAFT
    )
    channel = models.CharField(
        _("channel"), max_length=12, choices=Channel.choices, default=Channel.EMAIL
    )

    # --- who (section 36) -------------------------------------------------
    icp = models.ForeignKey(
        "intelligence.ICP",
        verbose_name=_("ICP"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="campaigns",
    )
    #: The targeting this campaign was built from, kept for reporting. The
    #: audience itself is the set of enrolments, not a filter re-run later: a
    #: campaign that silently grows because a saved search now matches more
    #: companies is a campaign nobody approved.
    countries = models.JSONField(_("target countries"), default=list, blank=True)
    industries = models.JSONField(_("target industries"), default=list, blank=True)

    # --- how --------------------------------------------------------------
    mailboxes = models.ManyToManyField(
        "messaging.MailboxConnection",
        verbose_name=_("mailboxes"),
        related_name="campaigns",
        blank=True,
    )
    approval_mode = models.CharField(
        _("approval mode"),
        max_length=16,
        choices=ApprovalMode.choices,
        default=ApprovalMode.REVIEW_FIRST,
    )
    personalize_mode = models.CharField(
        _("personalisation"),
        max_length=12,
        choices=PersonalizeMode.choices,
        default=PersonalizeMode.FIRST_STEP,
    )
    #: How many messages ``REVIEW_FIRST`` holds back for sign-off.
    review_first_count = models.PositiveSmallIntegerField(_("messages to review"), default=5)

    #: A ceiling for this campaign on top of each mailbox's own limit. Zero
    #: means no campaign ceiling. The mailbox limits still apply either way,
    #: because they are about that mailbox's reputation and no campaign
    #: setting is allowed to raise them.
    daily_cap = models.PositiveIntegerField(_("campaign daily cap"), default=0)

    #: Stop the sequence when somebody replies. On by default: following up
    #: after a reply is the behaviour that makes automated outreach obvious
    #: and resented.
    stop_on_reply = models.BooleanField(_("stop when they reply"), default=True)

    # --- when -------------------------------------------------------------
    starts_at = models.DateTimeField(_("starts at"), null=True, blank=True)
    ends_at = models.DateTimeField(_("ends at"), null=True, blank=True)

    # --- provenance of the decision ---------------------------------------
    created_by = models.ForeignKey(
        "accounts.User",
        verbose_name=_("created by"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="campaigns_created",
    )
    launched_by = models.ForeignKey(
        "accounts.User",
        verbose_name=_("launched by"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="campaigns_launched",
    )
    launched_at = models.DateTimeField(_("launched at"), null=True, blank=True)
    stopped_at = models.DateTimeField(_("stopped at"), null=True, blank=True)
    stop_reason = models.CharField(_("stopped because"), max_length=255, blank=True)

    class Meta:
        verbose_name = _("campaign")
        verbose_name_plural = _("campaigns")
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"], name="one_campaign_name_per_org"
            )
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="campaign_org_status_idx"),
        ]

    def __str__(self) -> str:
        return self.name

    def delete(self, *args: Any, **kwargs: Any) -> Any:
        """A campaign that has written messages cannot be deleted.

        Said here explicitly, because otherwise it happens by accident:
        deleting a campaign cascades to its steps, and ``Message.step`` is
        ``PROTECT``, so the database refuses with an error naming
        ``SequenceStep`` while listing ``Message`` rows. An invariant worth
        having is worth stating.

        And it is worth having. A campaign's messages are the record of what
        was sent to real people and when, which is what section 62 needs to
        demonstrate that opt-outs were honoured. ``stop()`` ends a campaign
        and keeps that record; nothing should quietly erase it.

        Erasing a *person* is a different request with its own path --
        ``compliance.erase()`` redacts the person and leaves the sending
        history intact, which is the correct shape for both obligations.
        """
        from apps.campaigns.message_models import Message

        if Message.all_objects.filter(campaign_id=self.pk).exists():
            raise models.ProtectedError(
                "This campaign has messages, which are the record of what was "
                "sent and when. Stop the campaign instead of deleting it.",
                set(),
            )
        return super().delete(*args, **kwargs)

    def personalizes(self, step: Any) -> bool:
        """Whether this step's messages are written per person."""
        if self.personalize_mode == PersonalizeMode.EVERY_STEP:
            return True
        if self.personalize_mode == PersonalizeMode.FIRST_STEP:
            return bool(getattr(step, "is_first", False))
        return False

    @property
    def is_sendable(self) -> bool:
        """Whether the scheduler may send for this campaign at all."""
        return self.status in SENDABLE_STATUSES

    @property
    def is_finished(self) -> bool:
        return self.status in FINISHED_STATUSES

    def problems(self) -> list[str]:
        """What stops this campaign launching, in words a customer can act on.

        Read by the pre-launch panel in 3.5 and by ``services.launch``. A
        campaign that cannot work should say so before it is approved, rather
        than failing quietly afterwards once per recipient.
        """
        from apps.messaging.models import MailboxStatus

        issues: list[str] = []
        if not self.steps.exists():
            issues.append("The campaign has no messages yet.")
        if not self.mailboxes.exists():
            issues.append("No mailbox is connected to send from.")
        elif not [
            m for m in self.mailboxes.all() if m.status == MailboxStatus.CONNECTED and m.has_secret
        ]:
            issues.append("None of the chosen mailboxes is connected, so nothing can be sent.")
        if not self.enrollments.exists():
            issues.append("Nobody is enrolled in the campaign.")
        return issues

    @property
    def can_launch(self) -> bool:
        return self.status in LAUNCHABLE_STATUSES and not self.problems()


class SequenceStep(TenantOwnedModel):
    """One message in a campaign's sequence (section 36).

    The delay is measured from the *previous* step, or from enrolment for step
    one, because that is how somebody writing a sequence thinks about it:
    "then wait three days". Storing an absolute offset from enrolment instead
    would mean inserting a step silently reschedules every step after it.
    """

    campaign = models.ForeignKey(
        Campaign,
        verbose_name=_("campaign"),
        on_delete=models.CASCADE,
        related_name="steps",
    )
    position = models.PositiveSmallIntegerField(_("position"))
    name = models.CharField(_("name"), max_length=120, blank=True)

    delay_days = models.PositiveSmallIntegerField(_("wait (days)"), default=0)
    delay_hours = models.PositiveSmallIntegerField(_("wait (hours)"), default=0)

    #: Templates. Phase 3.4's personalisation agent renders them per person;
    #: until then they are used as written.
    subject = models.CharField(_("subject"), max_length=500, blank=True)
    body = models.TextField(_("body"), blank=True)

    class Meta:
        verbose_name = _("sequence step")
        verbose_name_plural = _("sequence steps")
        ordering = ["campaign_id", "position"]
        constraints = [
            models.UniqueConstraint(
                fields=["campaign", "position"], name="one_step_per_position_per_campaign"
            )
        ]

    def __str__(self) -> str:
        return self.name or f"Step {self.position}"

    @property
    def delay(self) -> timedelta:
        return timedelta(days=self.delay_days, hours=self.delay_hours)

    @property
    def is_first(self) -> bool:
        return self.position == 1

    def problems(self) -> list[str]:
        issues: list[str] = []
        if not self.subject.strip():
            issues.append(f"Step {self.position} has no subject line.")
        if not self.body.strip():
            issues.append(f"Step {self.position} has no message body.")
        return issues


def next_position(campaign: Any) -> int:
    """The position a newly added step should take."""
    last = campaign.steps.order_by("-position").values_list("position", flat=True).first()
    return (last or 0) + 1


__all__ = [
    "FINISHED_STATUSES",
    "LAUNCHABLE_STATUSES",
    "SENDABLE_STATUSES",
    "ApprovalMode",
    "Campaign",
    "CampaignStatus",
    "Channel",
    "PersonalizeMode",
    "SequenceStep",
    "next_position",
]
