"""Booking, cancelling and remembering meetings (PRD section 45).

## Booking is a transaction, and the gate is inside it

``availability.can_book`` runs twice: once when the page is drawn, and again
inside the transaction with the conflicting rows locked. The second is the
real one. Two strangers looking at the same slot list both pass a read-only
check, and only the lock makes the second wait and then see the first.

## A meeting links an opportunity; it does not move one

Section 45 asks for "opportunity association" and that is exactly what this
does: the meeting is attached to the open deal with that person, or to none.
It does not advance a stage. ADR 0020 kept a reply label out of decisions and
ADR 0021 kept everything else out; a booking is a stronger signal than a
label and it is still not a salesperson's judgement about where a deal is.

What it does do is make the deal visible: a card with a meeting on it shows
one, and the person looking at the board moves it.

## A reminder goes through the same door as everything else

There is one send path in this product and the compliance guard sits behind
it (3.1, 3.2). A meeting reminder is no exception -- it is email to a human,
and it goes through ``send_message`` and ``assert_sendable`` like a campaign
message does.

Which means a guest who unsubscribed and then booked **does not get the
reminder**, and the reminder is recorded as blocked with the reason. That is
arguably over-cautious: they asked for the meeting. It is also the only
version with no path by which a bug emails a suppressed address, and the
organizer is shown the block so they can send a note from their own mailbox.
The one door stays one door.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import structlog
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.services import record_audit
from apps.common.tenancy import tenant_context
from apps.meetings import availability
from apps.meetings.models import (
    DECIDED_STATUSES,
    LIVE_STATUSES,
    BookingLink,
    Meeting,
    MeetingReminder,
    MeetingSource,
    MeetingStatus,
    ReminderStatus,
)

logger = structlog.get_logger(__name__)


class BookingError(Exception):
    """A booking was refused. Carries a sentence a stranger may read."""


@dataclass
class Booked:
    meeting: Meeting | None = None
    reason: str = ""
    #: Reminders scheduled. Zero is normal for a meeting inside the first
    #: offset -- a reminder due in the past is not sent late, it is not
    #: created.
    reminders: int = 0

    @property
    def ok(self) -> bool:
        return self.meeting is not None


def book(
    *,
    link: BookingLink,
    starts_at: datetime,
    guest_email: str,
    guest_name: str = "",
    guest_note: str = "",
    timezone_name: str = "",
    source: str = MeetingSource.NATIVE,
    external_id: str = "",
    now: datetime | None = None,
) -> Booked:
    """Take a booking, or explain why not.

    Returns rather than raises on a refusal: every refusal here is something
    a stranger on a public page has to read, and an exception type is not a
    sentence.
    """
    now = now or timezone.now()
    organization = link.organization

    with tenant_context(organization=organization):
        try:
            with transaction.atomic():
                # The real check: inside the transaction, rows locked.
                verdict = availability.can_book(link=link, starts_at=starts_at, now=now, lock=True)
                if not verdict.ok:
                    return Booked(reason=verdict.reason)

                person, company = _match_guest(organization=organization, email=guest_email)
                meeting = Meeting.objects.create(
                    organization=organization,
                    booking_link=link,
                    organizer=link.owner,
                    person=person,
                    company=company,
                    opportunity=_open_deal_for(organization=organization, person=person),
                    conversation=_thread_for(organization=organization, person=person),
                    campaign=_campaign_for(organization=organization, person=person),
                    guest_name=guest_name.strip()[:200],
                    guest_email=guest_email.strip().lower()[:254],
                    guest_note=guest_note,
                    starts_at=starts_at,
                    ends_at=starts_at + timedelta(minutes=link.duration_minutes),
                    timezone_name=timezone_name or link.timezone_name,
                    location=link.location,
                    status=MeetingStatus.SCHEDULED,
                    source=source,
                    external_id=external_id[:255],
                    # Recorded at the time, because it cannot be worked out
                    # later: the connection may be fresh now and was not then.
                    calendar_was_checked=verdict.calendar_checked,
                )
                scheduled = schedule_reminders(meeting=meeting, now=now)
        except IntegrityError:
            # The unique index on (organization, source, external_id). A
            # provider retrying its webhook is the common cause, and the
            # existing meeting is the right answer.
            existing = Meeting.all_objects.filter(
                organization=organization, source=source, external_id=external_id
            ).first()
            if existing is not None:
                return Booked(meeting=existing, reason="That booking is already recorded.")
            raise

    record_audit(
        organization=organization,
        action="meetings.booked",
        target=meeting,
        metadata={"source": source, "starts_at": starts_at.isoformat()},
    )
    from apps.notifications.models import Kind
    from apps.notifications.service import notify

    notify(
        organization=organization,
        kind=Kind.MEETING,
        code="meeting.booked",
        params={"who": guest_name or guest_email, "starts_at": starts_at.isoformat()},
        link="/meetings",
        dedupe_key=f"meeting:{meeting.public_id}",
    )
    logger.info(
        "meeting_booked",
        organization_id=str(organization.public_id),
        source=source,
        calendar_checked=verdict.calendar_checked,
    )
    return Booked(meeting=meeting, reminders=scheduled)


def schedule_reminders(*, meeting: Meeting, now: datetime | None = None) -> int:
    """Create the rows the sender will claim.

    A reminder whose moment has already passed is **not** created. Sending
    "your meeting is tomorrow" an hour before it starts is worse than
    sending nothing: it reads as a system that does not know what day it is.
    """
    now = now or timezone.now()
    link = meeting.booking_link
    offsets = list(link.reminder_offsets or []) if link is not None else []

    made = 0
    for minutes in sorted({int(value) for value in offsets if int(value) > 0}, reverse=True):
        due = meeting.starts_at - timedelta(minutes=minutes)
        if due <= now:
            continue
        MeetingReminder.objects.update_or_create(
            organization=meeting.organization,
            meeting=meeting,
            minutes_before=minutes,
            defaults={"due_at": due, "status": ReminderStatus.PENDING, "detail": ""},
        )
        made += 1
    return made


def cancel(
    *,
    meeting: Meeting,
    reason: str = "",
    by: Any = None,
    at: datetime | None = None,
) -> Meeting:
    """Call a meeting off, and stop the reminders.

    Cancelling without dropping the pending reminders is how somebody gets
    "your meeting is in an hour" about a meeting that was called off
    yesterday.
    """
    if meeting.status not in LIVE_STATUSES:
        return meeting

    now = at or timezone.now()
    with tenant_context(organization=meeting.organization), transaction.atomic():
        meeting.status = MeetingStatus.CANCELLED
        meeting.cancelled_at = now
        meeting.cancel_reason = reason[:300]
        meeting.outcome_set_by = by if getattr(by, "pk", None) else None
        meeting.outcome_set_at = now
        meeting.save(
            update_fields=[
                "status",
                "cancelled_at",
                "cancel_reason",
                "outcome_set_by",
                "outcome_set_at",
                "updated_at",
            ]
        )
        _drop_reminders(meeting, detail="The meeting was cancelled.")

    record_audit(
        organization=meeting.organization,
        action="meetings.cancelled",
        actor=by,
        target=meeting,
        metadata={"reason": reason[:120]},
    )
    return meeting


def reschedule(
    *,
    meeting: Meeting,
    starts_at: datetime,
    by: Any = None,
    now: datetime | None = None,
) -> Booked:
    """Move a meeting, keeping the old row pointing at the new one.

    The old meeting is not edited in place. "They moved it twice" is a thing
    a salesperson wants to see, and an edited row says it happened once.
    """
    link = meeting.booking_link
    if link is None:
        raise BookingError("This meeting was not booked through a link, so it cannot be moved.")

    result = book(
        link=link,
        starts_at=starts_at,
        guest_email=meeting.guest_email,
        guest_name=meeting.guest_name,
        guest_note=meeting.guest_note,
        timezone_name=meeting.timezone_name,
        now=now,
    )
    if not result.ok:
        return result

    with tenant_context(organization=meeting.organization), transaction.atomic():
        meeting.status = MeetingStatus.RESCHEDULED
        meeting.rescheduled_to = result.meeting
        meeting.outcome_set_by = by if getattr(by, "pk", None) else None
        meeting.outcome_set_at = timezone.now()
        meeting.save(
            update_fields=[
                "status",
                "rescheduled_to",
                "outcome_set_by",
                "outcome_set_at",
                "updated_at",
            ]
        )
        _drop_reminders(meeting, detail="The meeting was moved.")
    return result


def set_outcome(*, meeting: Meeting, status: str, by: Any = None, note: str = "") -> Meeting:
    """Record what actually happened. Only a person may call this.

    ``status`` must be one a person decides. A clock never writes `held`:
    a no-show and a two-hour deep dive look identical to a timestamp, and a
    show rate built on that is fiction (section 8.9).
    """
    if status not in DECIDED_STATUSES:
        raise BookingError(
            f"{status!r} is not an outcome a person sets. "
            f"Expected one of {sorted(DECIDED_STATUSES)}."
        )

    with tenant_context(organization=meeting.organization), transaction.atomic():
        meeting.status = status
        meeting.outcome_set_by = by if getattr(by, "pk", None) else None
        meeting.outcome_set_at = timezone.now()
        meeting.outcome_note = note[:300]
        if status == MeetingStatus.CANCELLED and meeting.cancelled_at is None:
            meeting.cancelled_at = meeting.outcome_set_at
        meeting.save(
            update_fields=[
                "status",
                "outcome_set_by",
                "outcome_set_at",
                "outcome_note",
                "cancelled_at",
                "updated_at",
            ]
        )
        _drop_reminders(meeting, detail="The meeting is over.")

    record_audit(
        organization=meeting.organization,
        action="meetings.outcome_recorded",
        actor=by,
        target=meeting,
        metadata={"status": status},
    )
    return meeting


def _drop_reminders(meeting: Meeting, *, detail: str) -> int:
    return MeetingReminder.all_objects.filter(
        meeting=meeting, status=ReminderStatus.PENDING
    ).update(status=ReminderStatus.CANCELLED, detail=detail[:300], updated_at=timezone.now())


def mark_awaiting_outcome(*, organization: Any = None, now: datetime | None = None) -> int:
    """Move meetings whose time has passed into "did this happen?".

    The only status a machine is allowed to write, and it is deliberately
    the one that asserts nothing. It exists so that a finished meeting
    appears in somebody's queue to be answered, rather than sitting in
    ``scheduled`` for ever looking like it is still coming.
    """
    now = now or timezone.now()
    rows = Meeting.all_objects.filter(status=MeetingStatus.SCHEDULED, ends_at__lte=now)
    if organization is not None:
        rows = rows.filter(organization=organization)
    return rows.update(status=MeetingStatus.AWAITING_OUTCOME, updated_at=now)


# --------------------------------------------------------------------------- #
# Reminders
# --------------------------------------------------------------------------- #


@dataclass
class ReminderRun:
    sent: int = 0
    blocked: list[str] = field(default_factory=list)
    failed: int = 0
    skipped: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "sent": self.sent,
            "blocked": len(self.blocked),
            "failed": self.failed,
            "skipped": self.skipped,
        }


def send_due_reminders(
    *, organization: Any = None, now: datetime | None = None, limit: int = 200
) -> ReminderRun:
    """Send every reminder that has come due.

    Each goes through ``send_message``, which means through the compliance
    guard. A guest who unsubscribed does not get one, and the row records
    that with the reason so the organizer can see the guest was not told.
    """
    from apps.messaging.delivery import OutboundMessage, send_message

    now = now or timezone.now()
    run = ReminderRun()

    rows = MeetingReminder.all_objects.filter(
        status=ReminderStatus.PENDING, due_at__lte=now
    ).select_related("meeting", "meeting__booking_link", "meeting__organization")
    if organization is not None:
        rows = rows.filter(organization=organization)

    for reminder in rows.order_by("due_at")[:limit]:
        meeting = reminder.meeting
        if meeting.status not in LIVE_STATUSES:
            reminder.status = ReminderStatus.CANCELLED
            reminder.detail = "The meeting is no longer happening."
            reminder.save(update_fields=["status", "detail", "updated_at"])
            run.skipped += 1
            continue

        link = meeting.booking_link
        mailbox = getattr(link, "mailbox", None)
        if mailbox is None:
            reminder.status = ReminderStatus.BLOCKED
            reminder.detail = "No mailbox is attached to this booking link."
            reminder.save(update_fields=["status", "detail", "updated_at"])
            run.blocked.append(meeting.guest_email)
            continue

        subject, text = compose_reminder(meeting=meeting, minutes_before=reminder.minutes_before)
        result = send_message(
            mailbox=mailbox,
            message=OutboundMessage(
                to=meeting.guest_email,
                subject=subject,
                text=text,
                person=meeting.person,
            ),
            # A reminder for a meeting somebody booked is not a cold email,
            # so it is not held until the mailbox's sending window opens.
            # It still goes through the guard -- that is not negotiable.
            ignore_window=True,
            at=now,
        )

        if result.sent:
            reminder.status = ReminderStatus.SENT
            reminder.sent_at = now
            reminder.detail = ""
            run.sent += 1
        elif result.blocked:
            reminder.status = ReminderStatus.BLOCKED
            reminder.detail = f"Not sent: {result.blocked_reason}"[:300]
            run.blocked.append(meeting.guest_email)
        else:
            reminder.status = ReminderStatus.FAILED
            reminder.detail = (result.error or "Unknown failure")[:300]
            run.failed += 1

        reminder.save(update_fields=["status", "sent_at", "detail", "updated_at"])

    logger.info("meeting_reminders_run", **run.as_dict())
    return run


def compose_reminder(*, meeting: Meeting, minutes_before: int) -> tuple[str, str]:
    """The reminder's words, in the guest's own timezone.

    Their zone, not the organizer's. A reminder that says 14:00 to somebody
    in Lagos about a meeting at 14:00 London is a missed meeting with a
    polite covering note.
    """
    from zoneinfo import ZoneInfo

    try:
        zone = ZoneInfo(meeting.timezone_name or "UTC")
    except Exception:
        zone = ZoneInfo("UTC")

    local = meeting.starts_at.astimezone(zone)
    when = local.strftime("%A %d %B at %H:%M")
    how_soon = "tomorrow" if minutes_before >= 1440 else "soon"

    what = meeting.booking_link.title if meeting.booking_link else "our meeting"
    subject = f"Reminder: {what} {how_soon}"
    lines = [
        f"Hello{' ' + meeting.guest_name.split()[0] if meeting.guest_name else ''},",
        "",
        f"This is a reminder about our meeting on {when} ({meeting.timezone_name}).",
    ]
    if meeting.location:
        lines += ["", f"Where: {meeting.location}"]
    lines += ["", "If you need to move it, just reply to this message."]
    return subject, "\n".join(lines)


# --------------------------------------------------------------------------- #
# Matching a guest to what we already know
# --------------------------------------------------------------------------- #


def _match_guest(*, organization: Any, email: str) -> tuple[Any, Any]:
    """The person and company behind a booking email, where we have them.

    Looked up, never created. A stranger booking a call is not grounds for
    adding them to a prospect database -- that is somebody else's data and
    section 61 is specific about provenance. If they are already a contact,
    the meeting attaches to them.
    """
    from apps.contacts.models import Person

    person = Person.all_objects.filter(
        organization=organization, email__iexact=email.strip()
    ).first()
    return person, getattr(person, "company", None)


def _open_deal_for(*, organization: Any, person: Any) -> Any:
    """The open opportunity with this person, where there is one.

    Associated, never advanced. A booking is a strong signal and it is still
    not a salesperson's judgement about where the deal is (ADR 0021).
    """
    if person is None:
        return None
    from apps.pipeline.models import Opportunity

    return (
        Opportunity.all_objects.filter(
            organization=organization, person=person, closed_at__isnull=True
        )
        .order_by("-last_activity_at")
        .first()
    )


def _thread_for(*, organization: Any, person: Any) -> Any:
    if person is None:
        return None
    from apps.messaging.conversation_models import Conversation

    return (
        Conversation.all_objects.filter(organization=organization, person=person)
        .order_by("-last_inbound_at")
        .first()
    )


def _campaign_for(*, organization: Any, person: Any) -> Any:
    """Which campaign, if any, led to this. Section 46 asks later."""
    thread = _thread_for(organization=organization, person=person)
    return getattr(thread, "campaign", None)


__all__ = [
    "Booked",
    "BookingError",
    "ReminderRun",
    "book",
    "cancel",
    "compose_reminder",
    "mark_awaiting_outcome",
    "reschedule",
    "schedule_reminders",
    "send_due_reminders",
    "set_outcome",
]


def connect_calendar_oauth(*, organization: Any, user: Any, provider: str, grant: Any) -> Any:
    """Store the calendar a person just signed in to, and prove it by reading it.

    Connected only after a first read of busy times succeeds. A calendar that
    cannot be read must not look connected, because availability would then
    claim to have checked something it never could. Signing in again for the
    same address replaces the credential and keeps the connection.
    """
    from apps.common.tenancy import tenant_context
    from apps.meetings.models import CalendarConnection, ConnectionStatus
    from apps.meetings.providers import sync_busy
    from apps.messaging import oauth

    with tenant_context(organization=organization):
        connection = CalendarConnection.objects.filter(
            organization=organization, user=user, provider=provider, calendar_name=grant.email
        ).first()
        if connection is None:
            connection = CalendarConnection(
                organization=organization,
                user=user,
                provider=provider,
                calendar_name=grant.email,
                external_id="primary" if provider == "google" else "",
            )
        connection.status = ConnectionStatus.PENDING
        connection.set_secret(grant.refresh_token)
        connection.save()

    oauth.forget_token(connection, oauth.CALENDAR)
    try:
        sync_busy(connection=connection)
    except Exception as exc:  # the reason is already on the connection for auth failures
        if connection.status != ConnectionStatus.ERROR:
            connection.status = ConnectionStatus.ERROR
            connection.last_error = str(exc)[:300]
            connection.save(update_fields=["status", "last_error", "updated_at"])
    connection.refresh_from_db()
    return connection
