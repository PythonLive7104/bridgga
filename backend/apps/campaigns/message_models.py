"""Enrolments and planned messages (PRD section 36).

Two models, each carrying one guarantee that the scheduler then relies on.

**``Enrollment`` is the audience.** A campaign's recipients are rows, created
once when somebody approves the audience -- not a saved search re-run at send
time. It also holds the mailbox: assigned once, at enrolment, so every message
in a thread comes from the same address. A follow-up arriving from a different
sender breaks threading in the recipient's client and reads as a mailing list.

**``Message`` is written before it is sent, never after.** One row per step per
enrolment, created at plan time with its final text, and
``unique(enrollment, step)`` means a duplicate send is prevented by the
schema rather than by the scheduler being careful. Two workers racing for the
same follow-up produce an ``IntegrityError``, not two emails.

**Approval is a status, not a flag.** A message needing sign-off sits in
``AWAITING_APPROVAL``, and the scheduler only ever looks at ``PLANNED``. Had
approval been a boolean alongside the status, every query that forgot to test
it would send unapproved messages; this way the invariant lives in the one
place the scheduler reads.

**The text is rendered at plan time and stored.** Approving a message whose
body is then regenerated at send time is not an approval of anything. What was
shown is what goes out.
"""

from __future__ import annotations

from typing import Any

from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.common.models import TenantOwnedModel


class EnrollmentStatus(models.TextChoices):
    ACTIVE = "active", _("In the sequence")
    #: Reached the end of the sequence with no reply.
    COMPLETED = "completed", _("Finished")
    #: Stopped because they answered. The outcome the campaign wanted.
    REPLIED = "replied", _("Replied")
    UNSUBSCRIBED = "unsubscribed", _("Unsubscribed")
    BOUNCED = "bounced", _("Bounced")
    #: Removed by a human, or by the campaign being stopped.
    STOPPED = "stopped", _("Stopped")


#: Enrolments the scheduler will plan further messages for.
OPEN_ENROLLMENT_STATUSES = frozenset({EnrollmentStatus.ACTIVE})


class Enrollment(TenantOwnedModel):
    """One person in one campaign."""

    campaign = models.ForeignKey(
        "campaigns.Campaign",
        verbose_name=_("campaign"),
        on_delete=models.CASCADE,
        related_name="enrollments",
    )
    person = models.ForeignKey(
        "contacts.Person",
        verbose_name=_("person"),
        on_delete=models.CASCADE,
        related_name="enrollments",
    )
    #: Denormalised for reporting and for the scheduler's recipient-timezone
    #: lookup, which prefers the company's country when the person has none.
    company = models.ForeignKey(
        "companies.Company",
        verbose_name=_("company"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="enrollments",
    )
    lead = models.ForeignKey(
        "leads.Lead",
        verbose_name=_("lead"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="enrollments",
    )
    #: Assigned at enrolment and not changed. See the module docstring.
    mailbox = models.ForeignKey(
        "messaging.MailboxConnection",
        verbose_name=_("mailbox"),
        on_delete=models.PROTECT,
        related_name="enrollments",
    )

    # --- experiment arms (section 8.10) -----------------------------------
    #: Who this person is, as a human classified them while building the
    #: audience. Never randomised -- see ``experiment_models``.
    segment = models.ForeignKey(
        "campaigns.Segment",
        verbose_name=_("segment"),
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="enrollments",
    )
    #: What this person is being offered, assigned once and held for the
    #: whole sequence.
    offer = models.ForeignKey(
        "campaigns.Offer",
        verbose_name=_("offer"),
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="enrollments",
    )

    status = models.CharField(
        _("status"),
        max_length=14,
        choices=EnrollmentStatus.choices,
        default=EnrollmentStatus.ACTIVE,
    )
    #: The position of the last step planned for this person. Zero means
    #: nothing has been planned yet.
    last_position = models.PositiveSmallIntegerField(_("last step planned"), default=0)

    enrolled_at = models.DateTimeField(_("enrolled at"), auto_now_add=True)
    finished_at = models.DateTimeField(_("finished at"), null=True, blank=True)
    stop_reason = models.CharField(_("stopped because"), max_length=255, blank=True)

    #: The address as it was at enrolment. The person's email can change or be
    #: redacted by an erasure request; a sent message should still say where
    #: it went, and the compliance guard re-checks the live address anyway.
    email_at_enrollment = models.EmailField(_("address"), max_length=254, blank=True)

    class Meta:
        verbose_name = _("enrolment")
        verbose_name_plural = _("enrolments")
        ordering = ["-enrolled_at"]
        constraints = [
            # Section 36 and the Phase 3 exit gate: one person cannot be in
            # the same campaign twice. Enforced here rather than in the
            # enrolment service, because a service can be bypassed by an
            # import, a management command or a retry.
            models.UniqueConstraint(
                fields=["campaign", "person"], name="one_enrollment_per_person_per_campaign"
            )
        ]
        indexes = [
            models.Index(fields=["campaign", "status"], name="enrollment_campaign_status_idx"),
            models.Index(fields=["organization", "status"], name="enrollment_org_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.person} in {self.campaign}"

    @property
    def is_open(self) -> bool:
        return self.status in OPEN_ENROLLMENT_STATUSES

    def finish(self, status: str, reason: str = "") -> None:
        """End this enrolment. Idempotent, and never reopens one."""
        from django.utils import timezone

        if not self.is_open:
            return
        self.status = status
        self.stop_reason = reason[:255]
        self.finished_at = timezone.now()
        self.save(update_fields=["status", "stop_reason", "finished_at", "updated_at"])


class MessageStatus(models.TextChoices):
    #: Written, but a human still has to sign it off (section 36's approval
    #: modes). The scheduler does not look at these.
    AWAITING_APPROVAL = "awaiting_approval", _("Waiting for approval")
    #: Ready to go at ``scheduled_for``. The only status the scheduler sends.
    PLANNED = "planned", _("Planned")
    SENT = "sent", _("Sent")
    #: The provider or the mailbox refused it.
    FAILED = "failed", _("Failed")
    #: The compliance guard stopped it. Distinct from failed: nothing is
    #: wrong, and retrying must never be offered.
    BLOCKED = "blocked", _("Blocked")
    #: No longer wanted -- they replied, unsubscribed, or the campaign ended.
    SKIPPED = "skipped", _("Skipped")


#: Statuses the scheduler may act on.
SENDABLE_MESSAGE_STATUSES = frozenset({MessageStatus.PLANNED})

#: Statuses that mean a delivery was attempted. Used for the per-mailbox
#: daily and hourly counts: a blocked message never touched the network and
#: must not consume somebody's allowance.
ATTEMPTED_STATUSES = frozenset({MessageStatus.SENT, MessageStatus.FAILED})


class Message(TenantOwnedModel):
    """One planned or delivered message."""

    campaign = models.ForeignKey(
        "campaigns.Campaign",
        verbose_name=_("campaign"),
        on_delete=models.CASCADE,
        related_name="messages",
    )
    enrollment = models.ForeignKey(
        Enrollment,
        verbose_name=_("enrolment"),
        on_delete=models.CASCADE,
        related_name="messages",
    )
    #: ``PROTECT``: a step with messages against it cannot be deleted. See the
    #: campaign_models docstring -- cancelling the planned messages first is
    #: the point, not an inconvenience.
    step = models.ForeignKey(
        "campaigns.SequenceStep",
        verbose_name=_("step"),
        on_delete=models.PROTECT,
        related_name="messages",
    )
    person = models.ForeignKey(
        "contacts.Person",
        verbose_name=_("person"),
        on_delete=models.CASCADE,
        related_name="campaign_messages",
    )
    mailbox = models.ForeignKey(
        "messaging.MailboxConnection",
        verbose_name=_("mailbox"),
        on_delete=models.PROTECT,
        related_name="campaign_messages",
    )

    # --- experiment arms (section 8.10) -----------------------------------
    #: Copied from the enrolment and the step at plan time, not read through
    #: them. If somebody moves an enrolment to a different offer next month,
    #: what was already sent must keep saying what it actually was -- the
    #: same reasoning as ``to_address`` and the stored body.
    segment = models.ForeignKey(
        "campaigns.Segment",
        verbose_name=_("segment"),
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="messages",
    )
    offer = models.ForeignKey(
        "campaigns.Offer",
        verbose_name=_("offer"),
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="messages",
    )
    variant = models.ForeignKey(
        "campaigns.Variant",
        verbose_name=_("variant"),
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="messages",
    )

    status = models.CharField(
        _("status"),
        max_length=18,
        choices=MessageStatus.choices,
        default=MessageStatus.PLANNED,
        db_index=True,
    )
    scheduled_for = models.DateTimeField(_("scheduled for"), db_index=True)

    #: The address this was planned for, and the text as approved.
    to_address = models.EmailField(_("to"), max_length=254)
    subject = models.CharField(_("subject"), max_length=500, blank=True)
    body = models.TextField(_("body"), blank=True)

    #: The RFC 5322 ``Message-ID`` this message is sent with, set at plan
    #: time rather than read back from the provider (section 38, 3.8).
    #:
    #: Threading a reply means matching its ``In-Reply-To`` against something
    #: we sent. Relying on the id the provider *returns* leaves a gap: if the
    #: worker dies between the send succeeding and the id being saved, the
    #: message is in somebody's inbox and we can never recognise the answer.
    #: Deciding it beforehand closes that, and because it embeds this row's
    #: own ``public_id`` the match is an exact lookup rather than a guess.
    rfc_message_id = models.CharField(_("Message-ID"), max_length=255, blank=True, db_index=True)

    #: Why ``scheduled_for`` is what it is, when the recipient's local hours
    #: and the mailbox's window could not both be satisfied (step 3.3e).
    window_note = models.CharField(_("scheduling note"), max_length=255, blank=True)

    #: Whether an agent wrote this message or the template was used as
    #: written (section 38). Recorded rather than inferred from the text,
    #: because "was this personalised" is a question a customer asks about a
    #: campaign and the answer must not depend on guessing.
    personalized = models.BooleanField(_("personalised"), default=False)
    #: Why not, when it was not -- an invented quote, a template tell, a model
    #: error. The honest half of the feature: a customer can see which
    #: messages the agent declined to improve and what stopped it.
    personalization_note = models.CharField(_("personalisation note"), max_length=255, blank=True)

    approved_by = models.ForeignKey(
        "accounts.User",
        verbose_name=_("approved by"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="messages_approved",
    )
    approved_at = models.DateTimeField(_("approved at"), null=True, blank=True)

    #: When this was handed to the provider, whether or not it arrived. The
    #: per-mailbox allowance counts attempts, so it has to count on a field
    #: that a failure also sets -- ``sent_at`` alone would make every failed
    #: send free, which is the opposite of true: the connection was opened
    #: and the provider saw it.
    attempted_at = models.DateTimeField(_("attempted at"), null=True, blank=True, db_index=True)
    #: Set only on success. "Attempted" and "delivered" are different facts
    #: and one field cannot carry both.
    sent_at = models.DateTimeField(_("sent at"), null=True, blank=True, db_index=True)
    provider_message_id = models.CharField(_("provider id"), max_length=255, blank=True)
    error = models.CharField(_("error"), max_length=255, blank=True)
    blocked_reason = models.CharField(_("blocked because"), max_length=255, blank=True)
    skip_reason = models.CharField(_("skipped because"), max_length=255, blank=True)
    attempts = models.PositiveSmallIntegerField(_("attempts"), default=0)

    class Meta:
        verbose_name = _("message")
        verbose_name_plural = _("messages")
        ordering = ["scheduled_for"]
        constraints = [
            # The duplicate-send guarantee. Two schedulers racing for the
            # same follow-up get an IntegrityError instead of two emails.
            models.UniqueConstraint(
                fields=["enrollment", "step"], name="one_message_per_step_per_enrollment"
            )
        ]
        indexes = [
            # The scheduler's query: planned messages whose time has come.
            models.Index(fields=["status", "scheduled_for"], name="message_status_due_idx"),
            # The per-mailbox allowance count.
            models.Index(fields=["mailbox", "attempted_at"], name="message_mailbox_attempt_idx"),
            models.Index(fields=["campaign", "status"], name="message_campaign_status_idx"),
            # The arm report groups on these three.
            models.Index(
                fields=["organization", "segment", "offer", "variant"],
                name="message_arm_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.to_address}: {self.subject[:40]}"

    @property
    def is_sendable(self) -> bool:
        return self.status in SENDABLE_MESSAGE_STATUSES

    def approve(self, user: Any = None) -> None:
        """Release a message for sending. Only ever moves one status."""
        from django.utils import timezone

        if self.status != MessageStatus.AWAITING_APPROVAL:
            return
        self.status = MessageStatus.PLANNED
        self.approved_by = user
        self.approved_at = timezone.now()
        self.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])

    def skip(self, reason: str) -> None:
        """Drop a message that is no longer wanted.

        Only applies to one that has not gone out. A sent message cannot be
        unsent, and recording it as skipped would make the campaign's own
        history wrong.
        """
        if self.status in {MessageStatus.SENT, MessageStatus.BLOCKED, MessageStatus.FAILED}:
            return
        self.status = MessageStatus.SKIPPED
        self.skip_reason = reason[:255]
        self.save(update_fields=["status", "skip_reason", "updated_at"])


__all__ = [
    "ATTEMPTED_STATUSES",
    "OPEN_ENROLLMENT_STATUSES",
    "SENDABLE_MESSAGE_STATUSES",
    "Enrollment",
    "EnrollmentStatus",
    "Message",
    "MessageStatus",
]
