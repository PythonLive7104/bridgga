"""What goes out, and when (PRD sections 36 and 39).

The scheduler is the only thing that decides a campaign message should be
delivered now. It owns four limits, and none of them is a campaign setting:

1. the campaign must be running, and the enrolment still open;
2. the mailbox must be able to send at all -- connected, credentialled, and
   inside its own sending hours (3.2's rules, called rather than copied);
3. the mailbox's daily allowance, which is 3.2's warmup ramp, counted from
   real ``Message`` rows rather than a column somebody has to remember to
   increment;
4. the mailbox's rolling hourly limit.

**It sends through ``delivery.send_message`` and nothing else**, so the
compliance guard from 3.1 sits in front of every campaign message without the
scheduler having to know that it does. An architecture test in
``tests/test_compliance.py`` fails the build if this module ever grows its own
send call.

## The timezone rule (step 3.3e)

Two clocks disagree. The mailbox has sending hours, set by the sender to
protect their own domain. The recipient has local business hours, and a
message landing at 03:00 reads as automated whatever it says.

**The mailbox window is a hard constraint and the recipient's hours are a
preference.** When both can hold, the message waits for a moment that
satisfies both. When they cannot -- a London mailbox sending 08:00 to 18:00
and a recipient in Auckland -- the mailbox window wins, the message is sent
inside it, and ``Message.window_note`` records that the recipient's local
hours could not be met. See ``docs/adr/0013-two-clocks-and-the-mailbox-wins.md``.

The reasoning: the recipient's local hours affect how one message reads, while
the mailbox window affects whether the domain can deliver at all. Silently
widening the sender's window to suit a recipient trades a durable asset for a
marginal open rate, and the sender did not agree to it.

## Counting

Attempts count against an allowance, not successes: a failed send still opened
a connection and the provider still saw it. A *blocked* message never reached
the network, so it costs nothing -- see ``ATTEMPTED_STATUSES``.

Counts are re-read per message rather than cached across a run. A few hundred
indexed counts in a background task is not worth the risk of a stale number
quietly overshooting a reputation limit.
"""

from __future__ import annotations

import zoneinfo
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

import structlog
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.campaigns import assignment, personalization
from apps.campaigns.models import (
    ATTEMPTED_STATUSES,
    SENDABLE_STATUSES,
    ApprovalMode,
    Enrollment,
    EnrollmentStatus,
    Message,
    MessageStatus,
)
from apps.compliance import abuse
from apps.compliance.guard import Suppressed, assert_sendable
from apps.messaging.delivery import NotSendable, OutboundMessage, check_mailbox, send_message

logger = structlog.get_logger(__name__)

#: The recipient's local business hours, as a preference rather than a rule.
#: Deliberately narrower than a mailbox window: this is "when a person is
#: likely at their desk", not "when we are willing to send".
RECIPIENT_HOURS_START = time(9, 0)
RECIPIENT_HOURS_END = time(17, 0)
#: 0 is Monday, matching ``date.weekday()``.
RECIPIENT_DAYS = frozenset({0, 1, 2, 3, 4})

#: How far ahead to look for a moment that suits both clocks before giving up
#: and using the mailbox window alone. Two weeks is long enough to cover any
#: timezone pair and any sending window; past that, no such moment exists.
HORIZON_HOURS = 336

#: The minimum gap between two messages to the same person from the same
#: organization, across every campaign. Two days: long enough that two
#: campaigns cannot land on the same prospect in one morning, short enough
#: that a three-day sequence step is unaffected. Overridable per deployment
#: via ``CAMPAIGN_MIN_HOURS_BETWEEN_MESSAGES``, and zero disables it -- which
#: a deployment should have a reason for.
MIN_HOURS_BETWEEN_MESSAGES = int(getattr(settings, "CAMPAIGN_MIN_HOURS_BETWEEN_MESSAGES", 48))

UTC = zoneinfo.ZoneInfo("UTC")


# --------------------------------------------------------------------------- #
# Timezones
# --------------------------------------------------------------------------- #


def _zone(name: str) -> zoneinfo.ZoneInfo:
    try:
        return zoneinfo.ZoneInfo(name or "UTC")
    except Exception:
        return UTC


def recipient_zone(*, person: Any, company: Any = None, fallback: str = "UTC") -> tuple[Any, str]:
    """The recipient's timezone, and where it came from.

    Read from ``CountryProfile.timezones``, which the market work already
    seeds and maintains. A second hardcoded country table here would be a
    second source of truth, and it would drift.

    Returns the zone and a short note naming the source, so a scheduled time
    can explain itself rather than appearing arbitrary.
    """
    from apps.intelligence.country_models import CountryProfile

    code = (getattr(person, "country", "") or "").upper()
    source = "the recipient's country"
    if not code and company is not None:
        code = (getattr(company, "country", "") or "").upper()
        source = "the company's country"

    if code:
        zones = CountryProfile.objects.filter(code=code).values_list("timezones", flat=True).first()
        if zones:
            return _zone(zones[0]), f"{source} ({code})"
        return _zone(fallback), f"no timezone on record for {code}"

    return _zone(fallback), "no country on record for the recipient"


def _suits_recipient(moment: datetime, zone: Any) -> bool:
    local = moment.astimezone(zone)
    if local.weekday() not in RECIPIENT_DAYS:
        return False
    return RECIPIENT_HOURS_START <= local.time() <= RECIPIENT_HOURS_END


def next_send_time(
    *,
    mailbox: Any,
    zone: Any,
    earliest: datetime,
    horizon_hours: int = HORIZON_HOURS,
) -> tuple[datetime, str]:
    """The first moment at or after ``earliest`` that this message may be sent.

    Returns the moment and a note. An empty note means both clocks were
    satisfied; a populated one means the recipient's local hours were given up
    and says so.
    """
    # The exact requested moment, if it already suits everybody. Checked
    # first so a message due at 14:37 is not pushed to 15:00 for no reason.
    if mailbox.within_sending_window(earliest) and _suits_recipient(earliest, zone):
        return earliest, ""

    # Then hour by hour. Simple and obviously correct beats clever here: at
    # most 336 cheap in-memory checks, no database access.
    probe = earliest.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    mailbox_only: datetime | None = None
    for _ in range(horizon_hours):
        in_window = mailbox.within_sending_window(probe)
        if in_window and _suits_recipient(probe, zone):
            return probe, ""
        if in_window and mailbox_only is None:
            mailbox_only = probe
        probe += timedelta(hours=1)

    # The two clocks never agree. The mailbox window wins -- see the module
    # docstring and ADR 0013 -- and the message says why.
    if mailbox_only is not None:
        local = mailbox_only.astimezone(zone)
        return mailbox_only, (
            "Sent inside the mailbox's hours; this arrives at "
            f"{local:%H:%M} local time for the recipient, outside "
            f"{RECIPIENT_HOURS_START:%H:%M}-{RECIPIENT_HOURS_END:%H:%M}."
        )

    # The mailbox window itself is unreachable -- no sending days, most
    # likely. Return the requested moment and let ``check_mailbox`` refuse it
    # at send time with its own message, rather than inventing a time here.
    return earliest, "The mailbox has no sending hours that fit, so this will not go out."


# --------------------------------------------------------------------------- #
# Allowances
# --------------------------------------------------------------------------- #


def mailbox_local_day(mailbox: Any, at: datetime) -> date:
    return at.astimezone(_zone(mailbox.timezone_name)).date()


def sent_in_day(mailbox: Any, at: datetime) -> int:
    """Attempts made in the mailbox's own local day.

    The mailbox's day, not UTC's: the allowance protects this mailbox, and its
    sending window is already expressed in its own timezone. Counting by a
    different calendar would let a mailbox send its full allowance twice
    either side of midnight UTC.
    """
    zone = _zone(mailbox.timezone_name)
    local_day = at.astimezone(zone).date()
    start = datetime.combine(local_day, time.min, tzinfo=zone)
    return Message.all_objects.filter(
        mailbox=mailbox,
        status__in=ATTEMPTED_STATUSES,
        attempted_at__gte=start,
        attempted_at__lt=start + timedelta(days=1),
    ).count()


def sent_in_last_hour(mailbox: Any, at: datetime) -> int:
    """A rolling hour, not a clock hour.

    A clock hour permits the whole hourly limit at 10:59 and the whole limit
    again at 11:00, which is the burst the limit exists to prevent.
    """
    return Message.all_objects.filter(
        mailbox=mailbox,
        status__in=ATTEMPTED_STATUSES,
        attempted_at__gte=at - timedelta(hours=1),
    ).count()


@dataclass(slots=True)
class MailboxVerdict:
    """Whether a mailbox may send one more message right now, and why not."""

    can_send: bool
    reason: str = ""
    remaining_today: int = 0

    def __bool__(self) -> bool:
        return self.can_send


def mailbox_verdict(mailbox: Any, *, at: datetime | None = None) -> MailboxVerdict:
    """Ask 3.2's rules first, then this module's quotas."""
    at = at or timezone.now()

    # Status, credential and sending window: 3.2 owns these, so call them
    # rather than restating them and letting the two drift.
    try:
        check_mailbox(mailbox, at=at)
    except NotSendable as exc:
        return MailboxVerdict(can_send=False, reason=str(exc))

    allowance = mailbox.allowance_for(mailbox_local_day(mailbox, at))
    used = sent_in_day(mailbox, at)
    remaining = max(0, allowance - used)
    if remaining <= 0:
        ramp = " while warming up" if mailbox.is_warming_up else ""
        return MailboxVerdict(
            can_send=False,
            reason=f"{mailbox.email_address} has used its {allowance} for today{ramp}.",
            remaining_today=0,
        )

    if mailbox.hourly_limit and sent_in_last_hour(mailbox, at) >= mailbox.hourly_limit:
        return MailboxVerdict(
            can_send=False,
            reason=f"{mailbox.email_address} has sent its {mailbox.hourly_limit} for this hour.",
            remaining_today=remaining,
        )

    return MailboxVerdict(can_send=True, remaining_today=remaining)


def last_contacted(person: Any, organization: Any, *, before: datetime) -> datetime | None:
    """When this organization last sent this person anything, across campaigns."""
    return (
        Message.all_objects.filter(
            organization=organization,
            person=person,
            status__in=ATTEMPTED_STATUSES,
            # ``lte``, not ``lt``: every message in one scheduler pass shares
            # the same ``now``, so a strict comparison cannot see the message
            # sent moments earlier in the same pass -- which is exactly the
            # case this check exists for. The message being decided has no
            # ``attempted_at`` yet, so it cannot match itself.
            attempted_at__lte=before,
        )
        .order_by("-attempted_at")
        .values_list("attempted_at", flat=True)
        .first()
    )


def person_verdict(
    person: Any, organization: Any, *, at: datetime, floor_hours: int | None = None
) -> MailboxVerdict:
    """Whether this person may be contacted again yet.

    **Every other limit here protects the sender. This one protects the
    recipient**, and it is the only limit that notices a person enrolled in
    two campaigns at once.

    The per-campaign unique constraint stops somebody being enrolled twice in
    the *same* campaign, which is the obvious mistake. It does nothing about
    the real one: three campaigns running at once, each with its own perfectly
    reasonable audience, and one prospect who matches all three receiving
    three emails on a Tuesday morning from the same company. Found exactly
    that way, against real data, with two campaigns and two duplicated
    recipients -- and no per-campaign test could have caught it.

    Section 64 asks for volume thresholds. A sender-side threshold would not
    help: four hundred messages to four hundred people is fine, and three
    messages to one person is not.
    """
    floor = MIN_HOURS_BETWEEN_MESSAGES if floor_hours is None else floor_hours
    if floor <= 0:
        return MailboxVerdict(can_send=True)

    previous = last_contacted(person, organization, before=at)
    if previous is None:
        return MailboxVerdict(can_send=True)

    elapsed = at - previous
    if elapsed >= timedelta(hours=floor):
        return MailboxVerdict(can_send=True)

    hours = int(elapsed.total_seconds() // 3600)
    ago = f"{hours}h ago" if hours >= 1 else "moments ago, by another campaign"
    return MailboxVerdict(
        can_send=False,
        reason=(
            f"{person} was contacted {ago}; this organization waits "
            f"{floor}h between messages to one person."
        ),
    )


def campaign_sent_today(campaign: Any, *, at: datetime | None = None) -> int:
    """Attempts for this campaign in the organization's own day."""
    at = at or timezone.now()
    zone = _zone(getattr(campaign.organization, "timezone", "UTC"))
    local_day = at.astimezone(zone).date()
    start = datetime.combine(local_day, time.min, tzinfo=zone)
    return Message.all_objects.filter(
        campaign=campaign,
        status__in=ATTEMPTED_STATUSES,
        attempted_at__gte=start,
        attempted_at__lt=start + timedelta(days=1),
    ).count()


# --------------------------------------------------------------------------- #
# Planning
# --------------------------------------------------------------------------- #


def _needs_approval(campaign: Any) -> bool:
    """Whether the next message for this campaign needs a signature.

    ``REVIEW_FIRST`` counts messages a human has actually released -- approved
    or already sent -- so the review quota is spent by review, not by time
    passing.
    """
    mode = campaign.approval_mode
    if mode == ApprovalMode.AUTOMATIC:
        return False
    if mode == ApprovalMode.MANUAL:
        return True

    released = (
        Message.all_objects.filter(campaign=campaign)
        .filter(status__in={MessageStatus.SENT, MessageStatus.FAILED, MessageStatus.BLOCKED})
        .count()
        + Message.all_objects.filter(
            campaign=campaign, approved_at__isnull=False, status=MessageStatus.PLANNED
        ).count()
    )
    return released < campaign.review_first_count


def outstanding_message(enrollment: Any) -> Any | None:
    """The message this enrolment is already waiting on, if any."""
    return (
        Message.all_objects.filter(
            enrollment=enrollment,
            status__in={MessageStatus.PLANNED, MessageStatus.AWAITING_APPROVAL},
        )
        .order_by("scheduled_for")
        .first()
    )


def plan_next(enrollment: Any, *, now: datetime | None = None) -> Any | None:
    """Write the next message for this enrolment, or close it.

    **One message outstanding at a time.** Planning step three while step two
    is still queued would anchor its delay to the enrolment rather than to the
    send -- so "then wait three days" would silently become "three days after
    they joined the list" -- and a single beat tick would plan an entire
    sequence up front, before anybody had seen whether the first message
    worked. So an enrolment with something already queued returns that, and
    the next step is written once the current one has resolved.

    Idempotent either way: the unique constraint on (enrolment, step) means a
    racing second call collides rather than duplicating.
    """
    now = now or timezone.now()
    if not enrollment.is_open:
        return None

    waiting = outstanding_message(enrollment)
    if waiting is not None:
        return waiting

    campaign = enrollment.campaign
    step = campaign.steps.filter(position__gt=enrollment.last_position).order_by("position").first()
    if step is None:
        enrollment.finish(EnrollmentStatus.COMPLETED, "Reached the end of the sequence.")
        return None

    # The clock runs from the last thing that actually went out, not from the
    # plan: a step held three days for approval should not then fire its
    # follow-up immediately.
    previous = (
        Message.all_objects.filter(enrollment=enrollment, sent_at__isnull=False)
        .order_by("-sent_at")
        .first()
    )
    anchor = previous.sent_at if previous else enrollment.enrolled_at
    earliest = max(anchor + step.delay, now)

    zone, zone_source = recipient_zone(
        person=enrollment.person,
        company=enrollment.company,
        fallback=enrollment.mailbox.timezone_name,
    )
    scheduled_for, note = next_send_time(mailbox=enrollment.mailbox, zone=zone, earliest=earliest)
    if note:
        note = f"{note} Timezone from {zone_source}."

    address = enrollment.email_at_enrollment or (enrollment.person.email or "")
    status = MessageStatus.AWAITING_APPROVAL if _needs_approval(campaign) else MessageStatus.PLANNED

    # The experiment arm (section 8.10). Derived from the enrolment, so a
    # re-plan returns the same variant and cannot silently move somebody
    # between arms -- which would make the comparison measure a mixture
    # nobody designed. Copied onto the message rather than read through the
    # enrolment, so the record survives the enrolment being changed later.
    variant = assignment.assign_variant(enrollment=enrollment, step=step)
    subject, body = assignment.copy_for(step=step, variant=variant)

    # Personalisation (section 38). Done here, at plan time, rather than when
    # the message is sent -- so that the text a human approves is the text
    # that goes out, and so the paid model call sits in the planning task
    # instead of inside a send pass where it would slow delivery and spend
    # money per attempt rather than per message.
    #
    # It never raises: a rejected or failed personalisation returns the
    # template, which a human wrote. ``Message.personalization_note`` records
    # what happened.
    written = None
    if campaign.personalizes(step):
        written = personalization.personalize(
            organization=enrollment.organization,
            person=enrollment.person,
            step=step,
            subject=subject,
            body=body,
            offer=enrollment.offer,
        )
        subject, body = written.subject, written.body

    message, created = Message.all_objects.get_or_create(
        enrollment=enrollment,
        step=step,
        defaults={
            "organization": enrollment.organization,
            "campaign": campaign,
            "person": enrollment.person,
            "mailbox": enrollment.mailbox,
            "status": status,
            "scheduled_for": scheduled_for,
            "to_address": address,
            "segment": enrollment.segment,
            "offer": enrollment.offer,
            "variant": variant,
            # Phase 3.4 replaces these with personalised text. Until then the
            # template -- or the variant's copy -- is used as written, so what
            # is stored is still exactly what will be sent.
            "subject": subject,
            "body": body,
            "window_note": note[:255],
            "personalized": bool(written and written.personalized),
            "personalization_note": (written.note if written else "")[:255],
        },
    )

    if created and not message.rfc_message_id:
        # Derived from the row's own id, so an inbound In-Reply-To resolves
        # to exactly one message with no heuristics. Set after creation
        # because it needs the public_id the insert generated.
        domain = enrollment.mailbox.domain or "localhost"
        message.rfc_message_id = f"<{message.public_id}@{domain}>"
        message.save(update_fields=["rfc_message_id", "updated_at"])

    if created and enrollment.last_position < step.position:
        enrollment.last_position = step.position
        enrollment.save(update_fields=["last_position", "updated_at"])

    return message


def plan_campaign(campaign: Any, *, now: datetime | None = None) -> int:
    """Plan the next message for every open enrolment. Returns how many."""
    now = now or timezone.now()
    planned = 0
    for enrollment in Enrollment.all_objects.filter(
        campaign=campaign, status=EnrollmentStatus.ACTIVE
    ).select_related("campaign", "person", "company", "mailbox", "organization"):
        if plan_next(enrollment, now=now) is not None:
            planned += 1
    return planned


# --------------------------------------------------------------------------- #
# Sending
# --------------------------------------------------------------------------- #


@dataclass
class RunReport:
    """What one pass of the scheduler did."""

    sent: int = 0
    blocked: int = 0
    failed: int = 0
    skipped: int = 0
    held: int = 0
    #: Claimed by another pass between this one selecting it and locking it.
    #: Not a problem -- it is the row lock working -- but counted, because a
    #: pass that reports nothing happened and a pass that reports everything
    #: was already taken are different situations to debug.
    taken: int = 0
    reasons: list[str] = field(default_factory=list)

    @property
    def attempted(self) -> int:
        return self.sent + self.failed + self.blocked

    def as_dict(self) -> dict[str, Any]:
        return {
            "sent": self.sent,
            "blocked": self.blocked,
            "failed": self.failed,
            "skipped": self.skipped,
            "held": self.held,
            "taken": self.taken,
            "reasons": self.reasons[:20],
        }


def due_messages(*, now: datetime | None = None, limit: int = 200) -> Any:
    """Messages whose time has come, in the order they were meant to go.

    Only ``PLANNED``: a message awaiting approval is invisible here, which is
    the guarantee described in ``message_models``.
    """
    now = now or timezone.now()
    return (
        Message.all_objects.filter(
            status=MessageStatus.PLANNED,
            scheduled_for__lte=now,
            campaign__status__in=SENDABLE_STATUSES,
            enrollment__status=EnrollmentStatus.ACTIVE,
        )
        .select_related("campaign", "enrollment", "mailbox", "person", "organization", "step")
        .order_by("scheduled_for")[:limit]
    )


def _lock(queryset: Any) -> Any:
    """Row locks where the database has them.

    ``skip_locked`` is what makes two workers safe: each takes a different
    row rather than queueing behind the other. SQLite has neither, and the
    unique constraint on (enrolment, step) is what stops a duplicate there.
    """
    from django.db import connection

    if connection.features.has_select_for_update_skip_locked:
        return queryset.select_for_update(skip_locked=True)
    return queryset


def _record_blocked(message: Any, enrollment: Any, reason: str) -> str:
    """Mark a message blocked and end the enrolment behind it.

    One helper for both places that can discover a suppression, so the two
    cannot record it differently. A suppressed address is a property of the
    person rather than of this message, so the rest of the sequence is
    pointless too -- leaving the enrolment open would mean re-deciding this
    every pass for as long as the campaign runs.
    """
    message.status = MessageStatus.BLOCKED
    message.blocked_reason = reason[:255]
    message.save(update_fields=["status", "blocked_reason", "updated_at"])
    enrollment.finish(EnrollmentStatus.UNSUBSCRIBED, reason)
    return MessageStatus.BLOCKED


def send_one(message: Any, *, now: datetime | None = None, provider: Any = None) -> str:
    """Send one planned message. Returns what happened, as a status.

    Re-reads every condition inside a transaction, because anything may have
    changed between planning and now -- most importantly a reply, which must
    cancel a follow-up that was already written and queued.
    """
    now = now or timezone.now()

    with transaction.atomic():
        locked = _lock(Message.all_objects.filter(pk=message.pk)).first()
        if locked is None or locked.status != MessageStatus.PLANNED:
            return "taken"

        enrollment = locked.enrollment
        campaign = locked.campaign

        if not campaign.is_sendable:
            locked.skip(f"The campaign is {campaign.get_status_display().lower()}.")
            return MessageStatus.SKIPPED
        # The reply check. ``stop_on_reply`` closed the enrolment; this is
        # where the already-queued follow-up stops.
        if not enrollment.is_open:
            locked.skip(
                enrollment.stop_reason
                or f"The enrolment is {enrollment.get_status_display().lower()}."
            )
            return MessageStatus.SKIPPED
        if campaign.ends_at and now > campaign.ends_at:
            locked.skip("The campaign's end date has passed.")
            return MessageStatus.SKIPPED

        # Suppression before any of the holds below.
        #
        # ``delivery.send_message`` checks this too, and must: it is the door
        # every sender goes through and it cannot rely on its callers. But
        # reaching it requires passing the holds first, and a hold defers a
        # decision that suppression settles permanently. Without this, a
        # person who unsubscribes an hour after being emailed keeps a planned
        # message and an open enrolment for two more days, until the
        # frequency gap expires and the guard finally sees them. Found that
        # way in verification.
        #
        # "Never contact again" outranks "not yet", so it is asked first.
        try:
            assert_sendable(
                organization=locked.organization,
                address=locked.to_address,
                channel=campaign.channel,
                person=locked.person,
            )
        except Suppressed as exc:
            return _record_blocked(locked, enrollment, exc.reason)

        # Section 64. Checked here rather than left to the mailbox statuses
        # it set, so the *reason* travels with the refusal -- a campaign that
        # silently sends nothing is a support ticket.
        paused, why = abuse.is_sending_paused(locked.organization)
        if paused:
            return f"held: {why}"

        if campaign.daily_cap and campaign_sent_today(campaign, at=now) >= campaign.daily_cap:
            # Held, not skipped: tomorrow this is wanted again.
            return "held: the campaign has reached its daily cap."

        # The recipient's limit before the sender's: being contacted too
        # often is the recipient's problem, and they did not agree to any of
        # this. Checked here rather than at plan time because it depends on
        # what every *other* campaign has done since.
        recipient = person_verdict(locked.person, locked.organization, at=now)
        if not recipient.can_send:
            return f"held: {recipient.reason}"

        verdict = mailbox_verdict(locked.mailbox, at=now)
        if not verdict.can_send:
            return f"held: {verdict.reason}"

        locked.attempts += 1
        # Stamped before the provider is called, not after: a worker that
        # dies mid-send has still spent the mailbox's allowance, and the
        # count must say so.
        locked.attempted_at = now
        locked.save(update_fields=["attempts", "attempted_at", "updated_at"])

        try:
            result = send_message(
                mailbox=locked.mailbox,
                message=OutboundMessage(
                    to=locked.to_address,
                    subject=locked.subject,
                    text=locked.body,
                    campaign_id=str(campaign.public_id),
                    message_id=str(locked.public_id),
                    person=locked.person,
                    # So the reply can be threaded back to this row. The
                    # provider replaces its own generated id with this one.
                    headers=(
                        {"Message-ID": locked.rfc_message_id} if locked.rfc_message_id else {}
                    ),
                ),
                provider=provider,
                at=now,
                # CAN-SPAM and CASL require this in the footer. Passed from
                # the organization because the footer is built in the
                # delivery layer, which has no business reaching for it.
                postal_address=locked.organization.postal_address,
            )
        except NotSendable as exc:
            # ``mailbox_verdict`` asked this question a moment ago and said
            # yes, so arriving here means the answer changed underneath us --
            # the mailbox was paused, or its window closed mid-pass. Held
            # rather than failed: nothing was attempted and the message is
            # still wanted. Letting this propagate would abort the rest of
            # the pass over one message, which is how a window boundary
            # loses a batch.
            locked.attempted_at = None
            locked.save(update_fields=["attempted_at", "updated_at"])
            return f"held: {exc}"

        if result.sent:
            locked.status = MessageStatus.SENT
            # The moment this pass is reasoning about, not a fresh read of
            # the clock. Quotas were just evaluated against ``now``; stamping
            # a different instant would let the count and the decision
            # disagree about which day a message belongs to.
            locked.sent_at = now
            locked.provider_message_id = result.provider_message_id
            locked.save(update_fields=["status", "sent_at", "provider_message_id", "updated_at"])
            return MessageStatus.SENT

        if result.blocked:
            # Reached when the guard inside the delivery layer refuses
            # something this function's own earlier check let through -- a
            # suppression landing in the microseconds between them, or a
            # channel rule only the guard knows about.
            return _record_blocked(locked, enrollment, result.blocked_reason)

        locked.status = MessageStatus.FAILED
        locked.error = result.error[:255]
        locked.save(update_fields=["status", "error", "updated_at"])
        return MessageStatus.FAILED


def run_due(*, now: datetime | None = None, limit: int = 200, provider: Any = None) -> RunReport:
    """One pass: send everything due that may be sent.

    Nothing here retries. A message that could not go out stays ``PLANNED``
    and is picked up next pass, which is why a mailbox hitting its ceiling
    costs nothing but a delay.
    """
    now = now or timezone.now()
    report = RunReport()

    for message in list(due_messages(now=now, limit=limit)):
        outcome = send_one(message, now=now, provider=provider)
        if outcome == MessageStatus.SENT:
            report.sent += 1
        elif outcome == MessageStatus.BLOCKED:
            report.blocked += 1
        elif outcome == MessageStatus.FAILED:
            report.failed += 1
        elif outcome == MessageStatus.SKIPPED:
            report.skipped += 1
        elif outcome == "taken":
            report.taken += 1
        elif outcome.startswith("held"):
            report.held += 1
            reason = outcome.removeprefix("held:").strip()
            if reason and reason not in report.reasons:
                report.reasons.append(reason)

    logger.info("scheduler_run", **report.as_dict())
    return report


__all__ = [
    "HORIZON_HOURS",
    "MIN_HOURS_BETWEEN_MESSAGES",
    "RECIPIENT_DAYS",
    "RECIPIENT_HOURS_END",
    "RECIPIENT_HOURS_START",
    "MailboxVerdict",
    "RunReport",
    "campaign_sent_today",
    "due_messages",
    "last_contacted",
    "mailbox_local_day",
    "mailbox_verdict",
    "next_send_time",
    "outstanding_message",
    "person_verdict",
    "plan_campaign",
    "plan_next",
    "recipient_zone",
    "run_due",
    "send_one",
    "sent_in_day",
    "sent_in_last_hour",
]
