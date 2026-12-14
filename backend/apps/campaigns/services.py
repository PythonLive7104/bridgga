"""Campaign operations (PRD section 36).

Everything that changes a campaign's shape or its audience goes through here,
so the rules live in one place rather than in whichever view got written
first.

**Enrolment checks suppression before it writes a row.** The compliance guard
in the send path would catch a suppressed address anyway -- that is its job
and it is the backstop that cannot be bypassed. But catching it here means a
customer is told "41 of these 300 people have opted out" while they are
choosing the audience, instead of discovering it as 41 blocked messages
afterwards. The guard stays; this is earlier, not instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import structlog
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.campaigns import assignment, personalization
from apps.campaigns.models import (
    LAUNCHABLE_STATUSES,
    ApprovalMode,
    CampaignStatus,
    Enrollment,
    EnrollmentStatus,
    Message,
    MessageStatus,
    SequenceStep,
    next_position,
)

logger = structlog.get_logger(__name__)


class CampaignError(Exception):
    """A campaign operation that cannot be performed, with a reason to show."""


@dataclass
class EnrollReport:
    """What enrolling an audience actually did."""

    enrolled: list[Any] = field(default_factory=list)
    #: Address was suppressed, or the person has opted out.
    suppressed: list[str] = field(default_factory=list)
    #: Already in this campaign.
    duplicates: list[str] = field(default_factory=list)
    #: No usable email, or a status that says do not contact (section 60).
    unusable: list[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.enrolled)

    def as_dict(self) -> dict[str, Any]:
        return {
            "enrolled": len(self.enrolled),
            "suppressed": self.suppressed,
            "duplicates": self.duplicates,
            "unusable": self.unusable,
        }


def add_step(
    *,
    campaign: Any,
    subject: str = "",
    body: str = "",
    delay_days: int = 0,
    delay_hours: int = 0,
    name: str = "",
) -> Any:
    """Append a step to a campaign's sequence."""
    return SequenceStep.objects.create(
        organization=campaign.organization,
        campaign=campaign,
        position=next_position(campaign),
        name=name,
        subject=subject,
        body=body,
        delay_days=delay_days,
        delay_hours=delay_hours,
    )


def add_variant(*, step: Any, label: str, subject: str = "", body: str = "") -> Any:
    """Add a way of writing this step (section 8.10).

    Refuses once messages have been planned against the step. Adding a third
    variant halfway through would mean the arms were exposed to different
    windows of the campaign -- different days, a different mailbox warmup
    state, a different audience remainder -- and the comparison would be
    between those things as much as between the copy.
    """
    from apps.campaigns.experiment_models import Variant

    if Message.all_objects.filter(step=step).exists():
        raise CampaignError(
            "Messages have already been written for this step, so adding a "
            "variant now would compare arms that ran at different times. "
            "Add variants before launching."
        )

    return Variant.objects.create(
        organization=step.organization,
        step=step,
        label=label,
        subject=subject,
        body=body,
    )


def _pick_mailbox(campaign: Any, *, at: Any = None) -> Any:
    """The mailbox a new enrolment should be assigned to.

    Spread by current load, so three mailboxes share an audience instead of
    the first one carrying it until it hits its ceiling. Counted from
    enrolments rather than from messages sent, because the decision being made
    is "who will own this thread", and that is a commitment for the whole
    sequence rather than for today.
    """
    from apps.messaging.models import MailboxStatus

    usable = [
        m for m in campaign.mailboxes.all() if m.status == MailboxStatus.CONNECTED and m.has_secret
    ]
    if not usable:
        raise CampaignError("No connected mailbox on this campaign, so nobody can be enrolled.")

    counts = {m.pk: 0 for m in usable}
    for pk in Enrollment.all_objects.filter(campaign=campaign, mailbox_id__in=counts).values_list(
        "mailbox_id", flat=True
    ):
        counts[pk] = counts.get(pk, 0) + 1

    return min(usable, key=lambda m: (counts.get(m.pk, 0), m.pk))


def enroll(
    *,
    campaign: Any,
    people: Any,
    leads: Any = None,
    segment: Any = None,
    offers: Any = None,
) -> EnrollReport:
    """Put people into a campaign, reporting who could not be.

    Returns rather than raises for an unusable person: enrolling three hundred
    people will legitimately skip some, and that is a list to show, not three
    hundred exceptions to handle.

    ``segment`` labels this batch (section 8.10). It applies to everybody in
    the call rather than being derived per person, because a segment is a
    description of who the caller decided to approach -- "Kenyan logistics
    SaaS" is a statement about the list, and two batches with different
    segments are two calls.

    ``offers`` is the set to split across. One offer means everybody gets it;
    several means each person is assigned one deterministically and keeps it
    for the whole sequence. Assignment happens here, at enrolment, so the arm
    is fixed before a single message is written.
    """
    from apps.compliance.guard import Suppressed, assert_sendable
    from apps.contacts.models import UNSENDABLE_CONTACT_STATUSES

    report = EnrollReport()
    lead_by_person = {lead.person_id: lead for lead in (leads or [])}
    offer_list = [offer for offer in (offers or []) if offer.is_active]

    for person in people:
        label = person.email or str(person)

        if not person.email:
            report.unusable.append(f"{person}: no email address.")
            continue
        if person.email_status in UNSENDABLE_CONTACT_STATUSES:
            report.unusable.append(f"{label}: {person.get_email_status_display().lower()}.")
            continue

        try:
            assert_sendable(
                organization=campaign.organization,
                address=person.email,
                channel=campaign.channel,
                person=person,
            )
        except Suppressed as exc:
            report.suppressed.append(f"{label}: {exc.reason}")
            continue

        try:
            with transaction.atomic():
                enrollment = Enrollment.objects.create(
                    organization=campaign.organization,
                    campaign=campaign,
                    person=person,
                    company=person.company,
                    lead=lead_by_person.get(person.pk),
                    mailbox=_pick_mailbox(campaign),
                    segment=segment,
                    email_at_enrollment=person.email,
                )
        except IntegrityError:
            # The unique constraint did its job. Not an error to the caller:
            # re-running an enrolment with an overlapping list is normal.
            report.duplicates.append(label)
            continue

        # After the insert, because the assignment is keyed on the
        # enrolment's own public id -- which is what makes it reproducible
        # rather than a coin flip somebody has to remember to store.
        if offer_list:
            enrollment.offer = assignment.assign_offer(enrollment=enrollment, offers=offer_list)
            enrollment.save(update_fields=["offer", "updated_at"])

        report.enrolled.append(enrollment)

    logger.info(
        "campaign_enrolled",
        campaign=str(campaign.public_id),
        organization_id=str(campaign.organization.public_id),
        **{k: v for k, v in report.as_dict().items() if k == "enrolled"},
    )
    return report


def launch(*, campaign: Any, user: Any = None, now: Any = None) -> Any:
    """Approve and start a campaign (section 8.4 -- a human does this).

    Refuses with the reasons rather than starting something that cannot work.
    Planning the first message for everybody happens here, so the pre-launch
    panel's numbers and what actually goes out come from the same code.
    """
    # Imported here rather than at module scope: ``prelaunch`` reads
    # ``estimate`` from this module, and the panel is the thing that decides
    # whether this function may proceed.
    from apps.campaigns import prelaunch, scheduler

    now = now or timezone.now()
    if campaign.status not in LAUNCHABLE_STATUSES:
        raise CampaignError(
            _("A campaign that is %(status)s cannot be launched.")
            % {"status": str(campaign.get_status_display()).lower()}
        )

    # The pre-launch panel is not advisory. A panel that says "you may not
    # send to these 41 people" next to a working launch button is a panel
    # nobody reads twice, so the same checks that render the page gate the
    # action -- and there is no flag to skip them, because the way past a
    # blocking note is to change the facts it describes.
    #
    # Samples are skipped: they cost a model call each and nothing here reads
    # them.
    panel = prelaunch.build(campaign=campaign, with_samples=False)
    if panel.blocking:
        raise CampaignError(
            " ".join(f"{note.message} {note.fix}".strip() for note in panel.blocking).strip()
        )

    starting_later = campaign.starts_at is not None and campaign.starts_at > now
    campaign.status = CampaignStatus.SCHEDULED if starting_later else CampaignStatus.RUNNING
    campaign.launched_by = user
    campaign.launched_at = now
    campaign.stop_reason = ""
    campaign.stopped_at = None
    campaign.save(
        update_fields=[
            "status",
            "launched_by",
            "launched_at",
            "stop_reason",
            "stopped_at",
            "updated_at",
        ]
    )

    planned = scheduler.plan_campaign(campaign, now=max(now, campaign.starts_at or now))
    logger.info(
        "campaign_launched",
        campaign=str(campaign.public_id),
        status=campaign.status,
        planned=planned,
    )
    return campaign


def pause(*, campaign: Any, reason: str = "") -> Any:
    """Stop sending, keep the plan.

    Planned messages are left alone rather than cancelled: a pause is
    reversible, and the scheduler already refuses to send for a campaign that
    is not running. Deleting the plan would make resuming reconstruct it, and
    anything reconstructed can come back different.
    """
    if campaign.status not in {CampaignStatus.RUNNING, CampaignStatus.SCHEDULED}:
        raise CampaignError(
            _("A campaign that is %(status)s cannot be paused.")
            % {"status": str(campaign.get_status_display()).lower()}
        )
    campaign.status = CampaignStatus.PAUSED
    campaign.stop_reason = reason[:255]
    campaign.save(update_fields=["status", "stop_reason", "updated_at"])
    logger.info("campaign_paused", campaign=str(campaign.public_id), reason=reason)

    from apps.notifications.models import Kind
    from apps.notifications.service import notify

    notify(
        organization=campaign.organization,
        kind=Kind.CAMPAIGN_PAUSED,
        title=f"Campaign paused: {campaign.name}",
        body=reason or "Paused by a person.",
        link="/campaigns",
        dedupe_key=f"paused:{campaign.public_id}:{timezone.localdate()}",
    )
    return campaign


def stop(*, campaign: Any, reason: str = "") -> Any:
    """End a campaign for good, and cancel what had not gone out.

    Unlike a pause this is final, so the planned messages are skipped --
    leaving them would mean a stopped campaign still had queued mail with a
    date on it, which is the sort of thing that sends six months later.
    """
    now = timezone.now()
    if campaign.is_finished:
        return campaign

    campaign.status = CampaignStatus.STOPPED
    campaign.stop_reason = reason[:255]
    campaign.stopped_at = now
    campaign.save(update_fields=["status", "stop_reason", "stopped_at", "updated_at"])

    cancelled = Message.all_objects.filter(
        campaign=campaign,
        status__in={MessageStatus.PLANNED, MessageStatus.AWAITING_APPROVAL},
    ).update(
        status=MessageStatus.SKIPPED,
        skip_reason=(reason or "The campaign was stopped.")[:255],
        updated_at=now,
    )
    Enrollment.all_objects.filter(campaign=campaign, status=EnrollmentStatus.ACTIVE).update(
        status=EnrollmentStatus.STOPPED,
        stop_reason=(reason or "The campaign was stopped.")[:255],
        finished_at=now,
        updated_at=now,
    )

    logger.info(
        "campaign_stopped",
        campaign=str(campaign.public_id),
        cancelled=cancelled,
        reason=reason,
    )
    return campaign


def record_reply(*, enrollment: Any, reason: str = "They replied.") -> Any:
    """A reply arrived. Stop following up.

    Phase 3.8 calls this from reply sync. It exists now because the scheduler
    needs the behaviour to be testable before the inbox exists, and because
    ``stop_on_reply`` is meaningless without it.
    """
    if not enrollment.campaign.stop_on_reply:
        return enrollment

    enrollment.finish(EnrollmentStatus.REPLIED, reason)
    skipped = Message.all_objects.filter(
        enrollment=enrollment,
        status__in={MessageStatus.PLANNED, MessageStatus.AWAITING_APPROVAL},
    ).update(status=MessageStatus.SKIPPED, skip_reason=reason[:255], updated_at=timezone.now())
    logger.info("enrollment_replied", enrollment=str(enrollment.public_id), skipped=skipped)
    return enrollment


def approve_message(*, message: Any, user: Any = None) -> Any:
    """Release one message, and release the rest once the quota is met.

    ``REVIEW_FIRST`` promises "approve the first few". Approving a message
    without this would give the mode nothing: the whole audience is planned
    at launch, so every message would be sitting in ``AWAITING_APPROVAL`` and
    the customer would have to sign off all of them -- which is
    ``MANUAL`` under a different name.

    So the few that were asked for are the few that are held, and signing off
    the last of them lets the others go. The alternative -- releasing
    messages three onwards before anybody has looked at one and two -- would
    mean the customer never actually reviewed anything.
    """
    message.approve(user)

    campaign = message.campaign
    if campaign.approval_mode != ApprovalMode.REVIEW_FIRST:
        return message

    approved = Message.all_objects.filter(campaign=campaign, approved_at__isnull=False).count()
    if approved < campaign.review_first_count:
        return message

    released = Message.all_objects.filter(
        campaign=campaign, status=MessageStatus.AWAITING_APPROVAL
    ).update(
        status=MessageStatus.PLANNED,
        approved_at=timezone.now(),
        approved_by=user,
        updated_at=timezone.now(),
    )
    logger.info(
        "review_quota_met",
        campaign=str(campaign.public_id),
        reviewed=approved,
        released=released,
    )
    return message


def estimate(*, campaign: Any) -> dict[str, Any]:
    """The numbers the pre-launch panel shows (section 36).

    Built here rather than in a view so that what is shown before launch and
    what ``launch`` then does come from one definition.
    """
    from apps.campaigns import scheduler

    enrolled = Enrollment.all_objects.filter(campaign=campaign).count()
    active = Enrollment.all_objects.filter(
        campaign=campaign, status=EnrollmentStatus.ACTIVE
    ).count()
    steps = campaign.steps.count()

    mailbox_capacity = 0
    mailbox_notes: list[str] = []
    for mailbox in campaign.mailboxes.all():
        verdict = scheduler.mailbox_verdict(mailbox)
        mailbox_capacity += mailbox.allowance_for()
        if not verdict.can_send:
            mailbox_notes.append(verdict.reason)

    daily = min(mailbox_capacity, campaign.daily_cap) if campaign.daily_cap else mailbox_capacity

    personalized_steps = [
        step for step in campaign.steps.order_by("position") if campaign.personalizes(step)
    ]

    return {
        "audience": enrolled,
        "active": active,
        "steps": steps,
        "personalize_mode": campaign.personalize_mode,
        "personalized_steps": len(personalized_steps),
        # Section 36: "estimated AI cost", before launch rather than after.
        # Micro-dollars, because a campaign of forty prospects costs a few
        # cents and rounding it to dollars would show zero.
        "estimated_ai_cost_micro_usd": personalization.estimated_cost_micro_usd(campaign=campaign),
        # Total messages if nobody replies. The upper bound, and said so --
        # stop_on_reply means the real number is lower, and promising the
        # lower one would understate what the customer is approving.
        "max_messages": active * steps,
        "daily_capacity": daily,
        "days_to_first_pass": (-(-active // daily) if daily else 0),
        "problems": campaign.problems(),
        "mailbox_warnings": mailbox_notes,
    }


__all__ = [
    "CampaignError",
    "EnrollReport",
    "add_step",
    "add_variant",
    "approve_message",
    "enroll",
    "estimate",
    "launch",
    "pause",
    "record_reply",
    "stop",
]
