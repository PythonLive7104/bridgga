"""Meetings and booking (PRD section 45).

Four things are defended here, in order of what it costs to get them wrong.

**Double-booking.** The cardinal failure of a booking tool: the person it
works for looks incompetent, in front of a stranger, because of software. The
conflict check runs twice and the second one is inside the transaction with
the rows locked, because a slot list is stale the moment it is drawn.

**Claiming a slot is free when nothing was checked.** With no calendar
connected, or a stale one, the product still offers the organizer's declared
hours -- which is useful -- but it must never present that as a checked
calendar. The two claims are different sentences and the product says which.

**Inventing an outcome from a clock.** When the end time passes nobody knows
whether the meeting happened. A no-show and a two-hour deep dive look
identical to a timestamp, so a status that said "held" would make the show
rate fiction (section 8.9).

**Emailing somebody who asked not to be.** A reminder is email to a human and
goes through the one send path and its compliance guard, like everything
else. A guest who unsubscribed does not get one, and the organizer is shown
the block rather than left to assume it was sent.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from datetime import time as clock
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from apps.common.tenancy import tenant_context
from apps.companies import services as company_services
from apps.compliance import services as compliance_services
from apps.contacts import services as contact_services
from apps.meetings import availability as slots
from apps.meetings import providers, webhooks
from apps.meetings import services as meeting_services
from apps.meetings.models import (
    NEEDS_APP_REGISTRATION,
    BookingLink,
    BusyBlock,
    CalendarConnection,
    CalendarProvider,
    ConnectionStatus,
    Meeting,
    MeetingReminder,
    MeetingSource,
    MeetingStatus,
    ReminderStatus,
)
from apps.messaging.models import MailboxConnection, MailboxProvider, MailboxStatus

pytestmark = pytest.mark.django_db

LAGOS = ZoneInfo("Africa/Lagos")


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


@pytest.fixture(autouse=True)
def regional_policies() -> None:
    from apps.compliance.policy_seed import seed_policies

    seed_policies()


@pytest.fixture
def monday() -> datetime:
    """A fixed Monday at 06:00 Lagos, so slot arithmetic is reproducible.

    Pinned rather than relative to "now": a suite that runs on a Saturday
    would otherwise exercise a different branch from one that runs on a
    Tuesday, and the failure would look like a flake.
    """
    return datetime(2027, 3, 1, 6, 0, tzinfo=LAGOS)


@pytest.fixture
def mailbox(organization: Any) -> MailboxConnection:
    with tenant_context(organization=organization):
        connection = MailboxConnection(
            organization=organization,
            provider=MailboxProvider.RESEND,
            email_address="ada@harmattanfleet.example",
            status=MailboxStatus.CONNECTED,
            timezone_name="Africa/Lagos",
            send_window_start=clock(0, 0),
            send_window_end=clock(23, 59),
            send_days=[0, 1, 2, 3, 4, 5, 6],
        )
        connection.set_secret("re_key")
        connection.save()
        return connection


@pytest.fixture
def link(organization: Any, owner: Any, mailbox: Any) -> BookingLink:
    with tenant_context(organization=organization):
        return BookingLink.objects.create(
            organization=organization,
            owner=owner,
            mailbox=mailbox,
            title="Intro call",
            slug="intro",
            duration_minutes=30,
            buffer_minutes=0,
            min_notice_hours=12,
            max_days_ahead=14,
            timezone_name="Africa/Lagos",
            available_days=[0, 1, 2, 3, 4],
            available_from=clock(9, 0),
            available_to=clock(12, 0),
            reminder_offsets=[1440, 60],
            location="Google Meet",
        )


@pytest.fixture
def make_person(organization: Any) -> Callable[..., Any]:
    def _make(email: str, name: str = "Kwame Mensah") -> Any:
        with tenant_context(organization=organization):
            company, _ = company_services.upsert_company(
                organization=organization,
                source="test",
                domain=email.split("@", 1)[1],
                name=name.split()[-1] + " Ltd",
                country="NG",
            )
            person, _ = contact_services.upsert_person(
                organization=organization,
                company=company,
                email=email,
                source="test",
                first_name=name.split()[0],
                full_name=name,
                country="NG",
            )
            return person

    return _make


def connect_calendar(
    *, organization: Any, user: Any, link: BookingLink, fresh: bool = True
) -> CalendarConnection:
    with tenant_context(organization=organization):
        connection = CalendarConnection(
            organization=organization,
            user=user,
            provider=CalendarProvider.CALENDLY,
            status=ConnectionStatus.CONNECTED,
            calendar_name="Work",
            synced_at=timezone.now() if fresh else timezone.now() - timedelta(days=3),
        )
        connection.set_secret("token")
        connection.set_webhook_secret("whsec_meetings")
        connection.save()
        link.calendar = connection
        link.save(update_fields=["calendar"])
        return connection


def at(day: int, hour: int, *, base: datetime) -> datetime:
    """A slot time, ``day`` days after the fixture Monday, at ``hour`` Lagos."""
    return (base + timedelta(days=day)).replace(hour=hour, minute=0, second=0, microsecond=0)


def real_slots(link: BookingLink, count: int = 2) -> list[datetime]:
    """Bookable times against the real clock.

    The service takes a ``now`` and the fixture Monday pins it, which is
    what makes the slot arithmetic reproducible. The HTTP layer has no such
    seam -- it reads the wall clock -- so a test that posts a fixture time
    to it is asking to book a meeting in March 2027 through a link whose
    horizon is a fortnight.
    """
    offered = slots.available(link).slots
    assert len(offered) >= count, "the link offered too few slots to test with"
    return [slot.starts_at for slot in offered[:count]]


# --------------------------------------------------------------------------- #
# Slots: what the declared hours allow
# --------------------------------------------------------------------------- #


def test_slots_respect_the_declared_days_and_hours(link: BookingLink, monday: Any) -> None:
    result = slots.available(link, now=monday)

    assert result.slots
    for slot in result.slots:
        local = slot.starts_at.astimezone(LAGOS)
        assert local.weekday() in {0, 1, 2, 3, 4}
        assert clock(9, 0) <= local.time() < clock(12, 0)


def test_a_slot_is_never_offered_inside_the_notice_period(link: BookingLink, monday: Any) -> None:
    """Without it, a booking link is a way for a stranger to put something
    in somebody's diary in nine minutes."""
    result = slots.available(link, now=monday)

    earliest = min(slot.starts_at for slot in result.slots)
    assert earliest >= monday + timedelta(hours=link.min_notice_hours)


def test_a_slot_is_never_offered_beyond_the_horizon(link: BookingLink, monday: Any) -> None:
    result = slots.available(link, now=monday)

    latest = max(slot.ends_at for slot in result.slots)
    assert latest <= monday + timedelta(days=link.max_days_ahead)


def test_the_buffer_spaces_the_slots_out(organization: Any, link: BookingLink, monday: Any) -> None:
    """A day of back-to-back calls with no room to write anything down."""
    link.buffer_minutes = 30
    link.save(update_fields=["buffer_minutes"])

    result = slots.available(link, now=monday)
    first_day = [
        slot
        for slot in result.slots
        if slot.starts_at.astimezone(LAGOS).date() == (monday + timedelta(days=1)).date()
    ]

    assert len(first_day) >= 2
    gap = first_day[1].starts_at - first_day[0].starts_at
    assert gap == timedelta(minutes=60)


def test_slots_are_walked_in_the_organisers_zone_not_by_utc_arithmetic(
    organization: Any, link: BookingLink
) -> None:
    """A link that silently started offering 08:00 in November would be a
    bug nobody could reproduce in July. London crosses a DST boundary on
    2027-03-28; the local opening hour must not move across it."""
    link.timezone_name = "Europe/London"
    link.save(update_fields=["timezone_name"])
    london = ZoneInfo("Europe/London")
    before_dst = datetime(2027, 3, 20, 6, 0, tzinfo=london)

    result = slots.available(link, now=before_dst)
    by_date: dict[Any, list[Any]] = {}
    for slot in result.slots:
        by_date.setdefault(slot.starts_at.astimezone(london).date(), []).append(slot)

    opening_hours = {
        min(group, key=lambda slot: slot.starts_at).starts_at.astimezone(london).hour
        for group in by_date.values()
        if group
    }
    assert opening_hours == {9}, f"the opening hour drifted: {opening_hours}"


# --------------------------------------------------------------------------- #
# An unchecked slot is not a free slot
# --------------------------------------------------------------------------- #


def test_with_no_calendar_the_slots_are_declared_hours_and_say_so(
    link: BookingLink, monday: Any
) -> None:
    result = slots.available(link, now=monday)

    assert result.slots
    assert not result.verified
    assert result.checked == slots.CHECKED_OUR_BOOKINGS
    assert result.unverified_because == slots.NO_CALENDAR
    assert "not been checked" in result.claim


def test_a_stale_calendar_is_not_a_checked_calendar(
    organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    """ "We looked last Tuesday" is not "they are free". A meeting booked
    this morning into a calendar synced last night is the exact collision
    this guards."""
    connect_calendar(organization=organization, user=owner, link=link, fresh=False)
    link.refresh_from_db()

    result = slots.available(link, now=monday)

    assert not result.verified
    assert result.unverified_because == slots.STALE_CALENDAR
    assert result.slots, "a stale calendar should still offer declared hours"


def test_a_paused_calendar_falls_back_rather_than_going_silently_stale(
    organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    connection = connect_calendar(organization=organization, user=owner, link=link)
    connection.status = ConnectionStatus.PAUSED
    connection.save(update_fields=["status"])
    link.refresh_from_db()

    result = slots.available(link, now=monday)

    assert not result.verified
    assert result.unverified_because == slots.PAUSED_CALENDAR


def test_a_fresh_calendar_makes_the_claim_a_checked_one(
    organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    connect_calendar(organization=organization, user=owner, link=link)
    link.refresh_from_db()

    result = slots.available(link, now=monday)

    assert result.verified
    assert result.checked == slots.CHECKED_CALENDAR
    assert "free in the organiser's calendar" in result.claim


def test_a_busy_block_removes_the_slot_it_covers(
    organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    connection = connect_calendar(organization=organization, user=owner, link=link)
    taken = at(1, 10, base=monday)
    with tenant_context(organization=organization):
        BusyBlock.objects.create(
            organization=organization,
            connection=connection,
            starts_at=taken,
            ends_at=taken + timedelta(hours=1),
        )
    link.refresh_from_db()

    offered = {slot.starts_at for slot in slots.available(link, now=monday).slots}

    assert taken not in offered
    assert at(1, 9, base=monday) in offered


def test_a_booked_meeting_removes_the_slot_whether_or_not_a_calendar_is_connected(
    organization: Any, link: BookingLink, monday: Any
) -> None:
    """Tier one certainty: we hold the row."""
    taken = at(1, 10, base=monday)
    meeting_services.book(link=link, starts_at=taken, guest_email="first@guest.example", now=monday)

    offered = {slot.starts_at for slot in slots.available(link, now=monday).slots}

    assert taken not in offered


def test_two_links_on_one_diary_do_not_offer_the_same_time(
    organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    """Somebody with three links has one diary, and two of them offering the
    same eleven o'clock is the most obvious way to double-book them."""
    with tenant_context(organization=organization):
        second = BookingLink.objects.create(
            organization=organization,
            owner=owner,
            title="Deep dive",
            slug="deep-dive",
            duration_minutes=30,
            buffer_minutes=0,
            min_notice_hours=12,
            max_days_ahead=14,
            timezone_name="Africa/Lagos",
            available_days=[0, 1, 2, 3, 4],
            available_from=clock(9, 0),
            available_to=clock(12, 0),
        )
    taken = at(1, 10, base=monday)
    meeting_services.book(link=link, starts_at=taken, guest_email="first@guest.example", now=monday)

    offered = {slot.starts_at for slot in slots.available(second, now=monday).slots}

    assert taken not in offered


# --------------------------------------------------------------------------- #
# The gate
# --------------------------------------------------------------------------- #


def test_booking_records_whether_a_calendar_backed_it(
    organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    """Recorded at the time, because it cannot be worked out later: the
    connection may be fresh now and was not then. It is what lets a
    double-booking be explained rather than merely apologised for."""
    unchecked = meeting_services.book(
        link=link, starts_at=at(1, 9, base=monday), guest_email="a@guest.example", now=monday
    )
    assert unchecked.ok
    assert unchecked.meeting.calendar_was_checked is False

    connect_calendar(organization=organization, user=owner, link=link)
    link.refresh_from_db()
    checked = meeting_services.book(
        link=link, starts_at=at(2, 9, base=monday), guest_email="b@guest.example", now=monday
    )

    assert checked.meeting.calendar_was_checked is True


def test_the_second_booking_of_a_slot_is_refused(
    organization: Any, link: BookingLink, monday: Any
) -> None:
    when = at(1, 10, base=monday)
    first = meeting_services.book(
        link=link, starts_at=when, guest_email="first@guest.example", now=monday
    )
    second = meeting_services.book(
        link=link, starts_at=when, guest_email="second@guest.example", now=monday
    )

    assert first.ok
    assert not second.ok
    assert "Somebody booked that time" in second.reason
    assert Meeting.all_objects.count() == 1


def test_an_overlapping_booking_is_refused_even_at_a_different_start(
    organization: Any, link: BookingLink, monday: Any
) -> None:
    link.duration_minutes = 60
    link.save(update_fields=["duration_minutes"])
    meeting_services.book(
        link=link, starts_at=at(1, 9, base=monday), guest_email="a@guest.example", now=monday
    )

    overlapping = meeting_services.book(
        link=link,
        starts_at=at(1, 9, base=monday) + timedelta(minutes=30),
        guest_email="b@guest.example",
        now=monday,
    )

    assert not overlapping.ok


def test_booking_inside_the_notice_period_is_refused_with_a_readable_reason(
    link: BookingLink, monday: Any
) -> None:
    result = meeting_services.book(
        link=link,
        starts_at=monday + timedelta(hours=2),
        guest_email="a@guest.example",
        now=monday,
    )

    assert not result.ok
    assert "12 hours' notice" in result.reason


def test_booking_outside_the_hours_is_refused(link: BookingLink, monday: Any) -> None:
    result = meeting_services.book(
        link=link, starts_at=at(1, 15, base=monday), guest_email="a@guest.example", now=monday
    )

    assert not result.ok
    assert "outside the organiser's hours" in result.reason


def test_booking_on_a_day_the_organiser_does_not_work_is_refused(
    link: BookingLink, monday: Any
) -> None:
    saturday = at(5, 10, base=monday)
    assert saturday.astimezone(LAGOS).weekday() == 5

    result = meeting_services.book(
        link=link, starts_at=saturday, guest_email="a@guest.example", now=monday
    )

    assert not result.ok
    assert "does not take meetings on that day" in result.reason


def test_an_inactive_link_takes_no_bookings(link: BookingLink, monday: Any) -> None:
    link.is_active = False
    link.save(update_fields=["is_active"])

    result = meeting_services.book(
        link=link, starts_at=at(1, 10, base=monday), guest_email="a@guest.example", now=monday
    )

    assert not result.ok
    assert "no longer taking bookings" in result.reason


# --------------------------------------------------------------------------- #
# Association, never advancement
# --------------------------------------------------------------------------- #


def test_booking_attaches_the_open_deal_without_moving_it(
    organization: Any, link: BookingLink, make_person: Any, monday: Any
) -> None:
    """Section 45 asks for opportunity association. A booking is a strong
    signal and it is still not a salesperson's judgement about where the
    deal is (ADR 0021)."""
    from apps.pipeline import services as pipeline_services
    from apps.pipeline.defaults import ensure_default_pipeline

    person = make_person("kwame@accraadworks.example")
    ensure_default_pipeline(organization=organization)
    deal = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    stage_before = deal.stage.name

    result = meeting_services.book(
        link=link, starts_at=at(1, 10, base=monday), guest_email=person.email, now=monday
    )

    deal.refresh_from_db()
    assert result.meeting.opportunity_id == deal.pk
    assert result.meeting.person_id == person.pk
    assert deal.stage.name == stage_before, "booking a meeting moved the deal"


def test_a_stranger_booking_is_not_added_to_the_prospect_database(
    organization: Any, link: BookingLink, monday: Any
) -> None:
    """A stranger booking a call is not grounds for creating a contact
    record about them. Section 61 is specific about provenance."""
    from apps.contacts.models import Person

    before = Person.all_objects.count()
    result = meeting_services.book(
        link=link,
        starts_at=at(1, 10, base=monday),
        guest_email="nobody@elsewhere.example",
        now=monday,
    )

    assert result.ok
    assert result.meeting.person_id is None
    assert Person.all_objects.count() == before


# --------------------------------------------------------------------------- #
# An outcome is never inferred from the clock
# --------------------------------------------------------------------------- #


def test_a_finished_meeting_is_asked_about_rather_than_assumed_held(
    organization: Any, link: BookingLink, monday: Any
) -> None:
    """A no-show and a two-hour deep dive look identical to a timestamp."""
    result = meeting_services.book(
        link=link, starts_at=at(1, 10, base=monday), guest_email="a@guest.example", now=monday
    )
    after = result.meeting.ends_at + timedelta(hours=1)

    moved = meeting_services.mark_awaiting_outcome(organization=organization, now=after)
    result.meeting.refresh_from_db()

    assert moved == 1
    assert result.meeting.status == MeetingStatus.AWAITING_OUTCOME
    assert result.meeting.status != MeetingStatus.HELD
    assert not result.meeting.outcome_is_known


def test_only_a_person_sets_an_outcome_and_it_records_who(
    organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    result = meeting_services.book(
        link=link, starts_at=at(1, 10, base=monday), guest_email="a@guest.example", now=monday
    )

    meeting_services.set_outcome(
        meeting=result.meeting, status=MeetingStatus.NO_SHOW, by=owner, note="Nobody joined."
    )
    result.meeting.refresh_from_db()

    assert result.meeting.status == MeetingStatus.NO_SHOW
    assert result.meeting.outcome_set_by_id == owner.pk
    assert result.meeting.outcome_set_at is not None
    assert result.meeting.outcome_is_known


def test_awaiting_outcome_is_not_an_outcome_a_person_can_set(
    organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    result = meeting_services.book(
        link=link, starts_at=at(1, 10, base=monday), guest_email="a@guest.example", now=monday
    )

    with pytest.raises(meeting_services.BookingError, match="not an outcome a person sets"):
        meeting_services.set_outcome(
            meeting=result.meeting, status=MeetingStatus.AWAITING_OUTCOME, by=owner
        )


def test_the_sweep_leaves_a_decided_meeting_alone(
    organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    result = meeting_services.book(
        link=link, starts_at=at(1, 10, base=monday), guest_email="a@guest.example", now=monday
    )
    meeting_services.set_outcome(meeting=result.meeting, status=MeetingStatus.HELD, by=owner)

    meeting_services.mark_awaiting_outcome(
        organization=organization, now=result.meeting.ends_at + timedelta(days=1)
    )
    result.meeting.refresh_from_db()

    assert result.meeting.status == MeetingStatus.HELD


# --------------------------------------------------------------------------- #
# Cancelling and moving
# --------------------------------------------------------------------------- #


def test_cancelling_frees_the_slot_and_keeps_the_row(
    organization: Any, link: BookingLink, monday: Any
) -> None:
    """A deleted row says the meeting never existed. "They booked and then
    cancelled an hour later" is a fact a salesperson wants."""
    when = at(1, 10, base=monday)
    result = meeting_services.book(
        link=link, starts_at=when, guest_email="a@guest.example", now=monday
    )

    meeting_services.cancel(meeting=result.meeting, reason="Something came up.")

    result.meeting.refresh_from_db()
    assert result.meeting.status == MeetingStatus.CANCELLED
    assert result.meeting.cancel_reason == "Something came up."
    assert when in {slot.starts_at for slot in slots.available(link, now=monday).slots}


def test_cancelling_drops_the_pending_reminders(
    organization: Any, link: BookingLink, monday: Any
) -> None:
    """Otherwise somebody gets "your meeting is in an hour" about a meeting
    called off yesterday."""
    result = meeting_services.book(
        link=link, starts_at=at(3, 10, base=monday), guest_email="a@guest.example", now=monday
    )
    assert result.reminders == 2

    meeting_services.cancel(meeting=result.meeting)

    assert not MeetingReminder.all_objects.filter(
        meeting=result.meeting, status=ReminderStatus.PENDING
    ).exists()


def test_moving_a_meeting_keeps_the_old_row_pointing_at_the_new_one(
    organization: Any, link: BookingLink, monday: Any
) -> None:
    """ "They moved it twice" is a thing a salesperson wants to see, and an
    edited row says it happened once."""
    original = meeting_services.book(
        link=link, starts_at=at(1, 10, base=monday), guest_email="a@guest.example", now=monday
    ).meeting

    moved = meeting_services.reschedule(
        meeting=original, starts_at=at(2, 10, base=monday), now=monday
    )

    original.refresh_from_db()
    assert moved.ok
    assert original.status == MeetingStatus.RESCHEDULED
    assert original.rescheduled_to_id == moved.meeting.pk
    assert moved.meeting.guest_email == original.guest_email


def test_a_move_into_a_taken_slot_leaves_the_original_alone(
    organization: Any, link: BookingLink, monday: Any
) -> None:
    original = meeting_services.book(
        link=link, starts_at=at(1, 10, base=monday), guest_email="a@guest.example", now=monday
    ).meeting
    meeting_services.book(
        link=link, starts_at=at(2, 10, base=monday), guest_email="b@guest.example", now=monday
    )

    moved = meeting_services.reschedule(
        meeting=original, starts_at=at(2, 10, base=monday), now=monday
    )

    original.refresh_from_db()
    assert not moved.ok
    assert original.status == MeetingStatus.SCHEDULED


# --------------------------------------------------------------------------- #
# Reminders go through the one door
# --------------------------------------------------------------------------- #


def test_a_reminder_due_in_the_past_is_not_created(
    organization: Any, link: BookingLink, monday: Any
) -> None:
    """Sending "your meeting is tomorrow" an hour before it starts reads as
    a system that does not know what day it is.

    Booked 22 hours ahead, so the day-before reminder's moment has already
    gone and only the hour-before one is owed.
    """
    now = monday.replace(hour=11)
    soon = meeting_services.book(
        link=link, starts_at=at(1, 9, base=monday), guest_email="a@guest.example", now=now
    )
    assert soon.ok, soon.reason

    offsets = set(
        MeetingReminder.all_objects.filter(meeting=soon.meeting).values_list(
            "minutes_before", flat=True
        )
    )
    assert 1440 not in offsets, "a reminder was scheduled for a moment already past"
    assert offsets == {60}


def test_a_due_reminder_is_sent_once(
    monkeypatch: Any, organization: Any, link: BookingLink, monday: Any
) -> None:
    from apps.messaging.delivery import SendResult

    sent: list[str] = []

    def fake_send(**kwargs: Any) -> SendResult:
        sent.append(kwargs["message"].to)
        return SendResult(sent=True, to=kwargs["message"].to, provider_message_id="x")

    monkeypatch.setattr("apps.messaging.delivery.send_message", fake_send)

    # 22 hours ahead, so only the hour-before reminder is owed. Further out
    # and both would be due at this clock, muddling the point -- which is
    # that one reminder goes exactly once.
    now = monday.replace(hour=11)
    result = meeting_services.book(
        link=link, starts_at=at(1, 9, base=monday), guest_email="a@guest.example", now=now
    )
    due = result.meeting.starts_at - timedelta(minutes=59)

    first = meeting_services.send_due_reminders(organization=organization, now=due)
    second = meeting_services.send_due_reminders(organization=organization, now=due)

    assert first.sent == 1
    assert second.sent == 0, "the same reminder went twice"
    assert sent == ["a@guest.example"]


def test_a_suppressed_guest_is_not_emailed_and_the_block_is_recorded(
    organization: Any, link: BookingLink, monday: Any
) -> None:
    """There is one send path and the guard sits behind it. A guest who
    unsubscribed and then booked does not get the reminder -- and the
    organizer is shown that, so they can send a note themselves."""
    now = monday.replace(hour=11)
    result = meeting_services.book(
        link=link, starts_at=at(1, 9, base=monday), guest_email="gone@guest.example", now=now
    )
    compliance_services.suppress(
        organization=organization, address="gone@guest.example", reason="unsubscribed"
    )
    due = result.meeting.starts_at - timedelta(minutes=59)

    run = meeting_services.send_due_reminders(organization=organization, now=due)

    assert run.sent == 0
    assert run.blocked == ["gone@guest.example"]
    reminder = MeetingReminder.all_objects.get(meeting=result.meeting, minutes_before=60)
    assert reminder.status == ReminderStatus.BLOCKED
    assert reminder.detail, "the organiser is not told why it was not sent"


def test_a_reminder_for_a_cancelled_meeting_is_dropped_rather_than_sent(
    organization: Any, link: BookingLink, monday: Any
) -> None:
    result = meeting_services.book(
        link=link, starts_at=at(3, 10, base=monday), guest_email="a@guest.example", now=monday
    )
    MeetingReminder.all_objects.filter(meeting=result.meeting).update(status=ReminderStatus.PENDING)
    result.meeting.status = MeetingStatus.CANCELLED
    result.meeting.save(update_fields=["status"])

    run = meeting_services.send_due_reminders(
        organization=organization, now=result.meeting.starts_at - timedelta(minutes=30)
    )

    assert run.sent == 0
    assert run.skipped >= 1


def test_a_reminder_reads_in_the_guests_timezone_not_the_organisers(
    organization: Any, link: BookingLink, monday: Any
) -> None:
    """A reminder saying 14:00 to somebody in London about a meeting at
    14:00 Lagos is a missed meeting with a polite covering note."""
    result = meeting_services.book(
        link=link,
        starts_at=at(1, 10, base=monday),
        guest_email="a@guest.example",
        timezone_name="Europe/London",
        now=monday,
    )

    _subject, body = meeting_services.compose_reminder(meeting=result.meeting, minutes_before=60)

    london = result.meeting.starts_at.astimezone(ZoneInfo("Europe/London"))
    assert london.strftime("%H:%M") in body
    assert "Europe/London" in body


# --------------------------------------------------------------------------- #
# The four integrations, honestly
# --------------------------------------------------------------------------- #


def test_google_and_microsoft_say_what_is_missing_rather_than_failing_on_click() -> None:
    """A connect button that redirects to a Google error page is worse than
    an honest absence: the person clicking it concludes the product is
    broken rather than unfinished."""
    for provider in (CalendarProvider.GOOGLE, CalendarProvider.MICROSOFT):
        capability = providers.describe(provider)
        assert not capability.available
        assert "app registration" in capability.blocked_by
        assert provider in NEEDS_APP_REGISTRATION


def test_calendly_and_calcom_can_be_connected_today() -> None:
    for provider in (CalendarProvider.CALENDLY, CalendarProvider.CALCOM):
        capability = providers.describe(provider)
        assert capability.available
        assert capability.sends_bookings
        assert not capability.blocked_by


def test_the_catalogue_puts_what_works_first() -> None:
    listed = providers.catalogue()

    assert [item["available"] for item in listed] == sorted(
        [item["available"] for item in listed], reverse=True
    )
    assert {item["provider"] for item in listed} == {
        CalendarProvider.GOOGLE,
        CalendarProvider.MICROSOFT,
        CalendarProvider.CALENDLY,
        CalendarProvider.CALCOM,
    }


def test_an_unreachable_provider_raises_rather_than_reporting_nobody_is_busy(
    organization: Any, owner: Any, link: BookingLink
) -> None:
    """An empty list of busy times means "they are free", which is the one
    claim this must never make by accident."""
    connection = connect_calendar(organization=organization, user=owner, link=link)
    connection.provider = CalendarProvider.GOOGLE
    connection.save(update_fields=["provider"])

    with pytest.raises(NotImplementedError, match="app registration"):
        providers.sync_busy(connection=connection)

    connection.refresh_from_db()
    assert connection.status == ConnectionStatus.ERROR
    assert connection.last_error


def test_a_sync_replaces_its_window_rather_than_merging_it(
    organization: Any, owner: Any, link: BookingLink
) -> None:
    """An event deleted in the source calendar has to disappear here. A
    merge leaves it blocking a slot for ever."""
    connection = connect_calendar(organization=organization, user=owner, link=link)
    now = timezone.now()
    first = providers.StubCalendar(
        busy=[
            providers.Busy(
                starts_at=now + timedelta(days=1),
                ends_at=now + timedelta(days=1, hours=1),
                external_id="one",
            )
        ]
    )
    providers.sync_busy(connection=connection, client=first, now=now)
    assert BusyBlock.all_objects.filter(connection=connection).count() == 1

    providers.sync_busy(connection=connection, client=providers.StubCalendar(busy=[]), now=now)

    assert BusyBlock.all_objects.filter(connection=connection).count() == 0


def test_a_sync_marks_the_connection_fresh(
    organization: Any, owner: Any, link: BookingLink
) -> None:
    connection = connect_calendar(organization=organization, user=owner, link=link, fresh=False)
    assert not connection.is_fresh

    providers.sync_busy(connection=connection, client=providers.StubCalendar())

    connection.refresh_from_db()
    assert connection.is_fresh


# --------------------------------------------------------------------------- #
# Webhooks
# --------------------------------------------------------------------------- #


def signed(body: bytes, secret: str = "whsec_meetings") -> str:
    import hashlib
    import hmac

    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def calendly_body(*, when: datetime, email: str, event: str = "invitee.created") -> bytes:
    import json

    return json.dumps(
        {
            "event": event,
            "payload": {
                "uri": "https://api.calendly.com/scheduled_events/EV123",
                "invitee": {"email": email, "name": "Kwame Mensah", "timezone": "Africa/Lagos"},
                "scheduled_event": {
                    "start_time": when.isoformat(),
                    "end_time": (when + timedelta(minutes=30)).isoformat(),
                },
            },
        }
    ).encode()


def test_an_unsigned_webhook_is_refused(
    organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    connection = connect_calendar(organization=organization, user=owner, link=link)
    body = calendly_body(when=at(1, 10, base=monday), email="a@guest.example")

    with pytest.raises(webhooks.WebhookRejected, match="no signature"):
        webhooks.handle(connection=connection, body=body, signature="")


def test_a_wrongly_signed_webhook_is_refused(
    organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    connection = connect_calendar(organization=organization, user=owner, link=link)
    body = calendly_body(when=at(1, 10, base=monday), email="a@guest.example")

    with pytest.raises(webhooks.WebhookRejected, match="did not match"):
        webhooks.handle(connection=connection, body=body, signature=signed(body, "wrong"))

    assert Meeting.all_objects.count() == 0


def test_a_connection_with_no_secret_fails_closed(
    organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    """Accepting anything while setup is half-done is an unauthenticated
    write into somebody's diary."""
    connection = connect_calendar(organization=organization, user=owner, link=link)
    connection.set_webhook_secret("")
    connection.save(update_fields=["webhook_secret_encrypted"])
    body = calendly_body(when=at(1, 10, base=monday), email="a@guest.example")

    with pytest.raises(webhooks.WebhookRejected, match="no webhook secret"):
        webhooks.handle(connection=connection, body=body, signature=signed(body))


def test_a_calendly_booking_becomes_a_meeting(
    organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    connection = connect_calendar(organization=organization, user=owner, link=link)
    when = at(1, 10, base=monday)
    body = calendly_body(when=when, email="kwame@accraadworks.example")

    outcome = webhooks.handle(connection=connection, body=body, signature=signed(body))

    assert "booked" in outcome
    meeting = Meeting.all_objects.get()
    assert meeting.source == MeetingSource.CALENDLY
    assert meeting.external_id == "EV123"
    assert meeting.guest_email == "kwame@accraadworks.example"
    # Their check, not ours.
    assert meeting.calendar_was_checked is False


def test_a_retried_webhook_does_not_make_a_second_meeting(
    organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    """Both providers retry. Without the unique index one booking becomes
    three meetings and three sets of reminders."""
    connection = connect_calendar(organization=organization, user=owner, link=link)
    body = calendly_body(when=at(1, 10, base=monday), email="a@guest.example")

    webhooks.handle(connection=connection, body=body, signature=signed(body))
    webhooks.handle(connection=connection, body=body, signature=signed(body))

    assert Meeting.all_objects.count() == 1


def test_a_provider_cancellation_cancels_rather_than_deletes(
    organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    connection = connect_calendar(organization=organization, user=owner, link=link)
    when = at(1, 10, base=monday)
    booking = calendly_body(when=when, email="a@guest.example")
    webhooks.handle(connection=connection, body=booking, signature=signed(booking))

    cancellation = calendly_body(when=when, email="a@guest.example", event="invitee.canceled")
    outcome = webhooks.handle(
        connection=connection, body=cancellation, signature=signed(cancellation)
    )

    assert "cancelled" in outcome
    meeting = Meeting.all_objects.get()
    assert meeting.status == MeetingStatus.CANCELLED


def test_an_unrecognised_payload_is_ignored_rather_than_raising(
    organization: Any, owner: Any, link: BookingLink
) -> None:
    """A provider adding an event type must not turn into a wall of 500s
    and a disabled webhook on their side."""
    import json

    connection = connect_calendar(organization=organization, user=owner, link=link)
    body = json.dumps({"event": "invitee.something_new", "payload": {}}).encode()

    outcome = webhooks.handle(connection=connection, body=body, signature=signed(body))

    assert "ignored" in outcome


def test_a_calcom_booking_parses_into_the_same_shape(monday: Any) -> None:
    when = at(1, 10, base=monday)
    parsed = webhooks.parse_calcom(
        {
            "triggerEvent": "BOOKING_CREATED",
            "payload": {
                "uid": "cal-abc",
                "startTime": when.isoformat(),
                "endTime": (when + timedelta(minutes=30)).isoformat(),
                "attendees": [
                    {"email": "a@guest.example", "name": "A Guest", "timeZone": "Europe/London"}
                ],
                "additionalNotes": "Looking forward.",
            },
        }
    )

    assert parsed["kind"] == "booked"
    assert parsed["external_id"] == "cal-abc"
    assert parsed["email"] == "a@guest.example"
    assert parsed["timezone"] == "Europe/London"
    assert parsed["note"] == "Looking forward."


# --------------------------------------------------------------------------- #
# The experiment report's demo column
# --------------------------------------------------------------------------- #


def test_a_booked_meeting_makes_the_demo_column_measurable(
    organization: Any, link: BookingLink, make_person: Any, monday: Any
) -> None:
    from apps.campaigns import experiments

    assert experiments.available_outcomes()["demo"] is False

    person = make_person("kwame@accraadworks.example")
    meeting_services.book(
        link=link, starts_at=at(1, 10, base=monday), guest_email=person.email, now=monday
    )

    assert experiments.available_outcomes()["demo"] is True


def test_a_cancelled_meeting_does_not_count_as_a_demo(
    organization: Any, link: BookingLink, make_person: Any, monday: Any
) -> None:
    """It was unbooked. A meeting awaiting its outcome still counts: the
    column counts bookings and nobody has said it did not happen."""
    from apps.campaigns import experiments

    person = make_person("kwame@accraadworks.example")
    result = meeting_services.book(
        link=link, starts_at=at(1, 10, base=monday), guest_email=person.email, now=monday
    )
    meeting_services.cancel(meeting=result.meeting)

    assert experiments.available_outcomes()["demo"] is False


# --------------------------------------------------------------------------- #
# The API
# --------------------------------------------------------------------------- #


def test_the_public_page_offers_slots_without_a_session(
    api_client: Any, organization: Any, link: BookingLink
) -> None:
    """The whole point is a link somebody who has never heard of this
    product can open."""
    response = api_client.get(f"/api/v1/meetings/book/{link.slug}")

    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Intro call"
    assert body["duration_minutes"] == 30
    assert isinstance(body["slots"], list)
    assert body["verified"] is False
    assert "not been checked" in body["claim"]


def test_the_public_page_does_not_tell_a_stranger_why_a_calendar_failed(
    api_client: Any, organization: Any, owner: Any, link: BookingLink
) -> None:
    """ "Their calendar sync is broken" is the organiser's business."""
    connect_calendar(organization=organization, user=owner, link=link, fresh=False)

    body = api_client.get(f"/api/v1/meetings/book/{link.slug}").json()

    assert "unverified_because" not in body
    assert "checked" not in body


def test_an_inactive_link_is_indistinguishable_from_a_missing_one(
    api_client: Any, organization: Any, link: BookingLink
) -> None:
    """A public URL should not confirm which slugs exist."""
    link.is_active = False
    link.save(update_fields=["is_active"])

    switched_off = api_client.get(f"/api/v1/meetings/book/{link.slug}")
    never_existed = api_client.get("/api/v1/meetings/book/no-such-link")

    assert switched_off.status_code == never_existed.status_code == 404


def test_a_stranger_can_book_and_gets_a_readable_refusal_on_a_clash(
    api_client: Any, organization: Any, link: BookingLink
) -> None:
    taken_at, free_at = real_slots(link)
    meeting_services.book(link=link, starts_at=taken_at, guest_email="first@guest.example")

    taken = api_client.post(
        f"/api/v1/meetings/book/{link.slug}",
        {"starts_at": taken_at.isoformat(), "email": "second@guest.example"},
        format="json",
    )
    free = api_client.post(
        f"/api/v1/meetings/book/{link.slug}",
        {
            "starts_at": free_at.isoformat(),
            "email": "second@guest.example",
            "name": "Second Guest",
        },
        format="json",
    )

    assert taken.status_code == 400
    assert "Somebody booked that time" in str(taken.json())
    assert free.status_code == 201
    assert free.json()["booked"] is True


def test_the_providers_endpoint_names_what_is_missing(
    auth_client: Any, owner: Any, organization: Any
) -> None:
    client = auth_client(owner, organization)
    response = client.get("/api/v1/meetings/calendars/providers")

    assert response.status_code == 200
    listed = {item["provider"]: item for item in response.json()["providers"]}
    assert listed["google"]["available"] is False
    assert "app registration" in listed["google"]["blocked_by"]
    assert listed["calendly"]["available"] is True


def test_connecting_google_is_refused_with_the_reason(
    auth_client: Any, owner: Any, organization: Any
) -> None:
    """A row that can never reach `connected` would sit in the list looking
    like a setup somebody half finished."""
    client = auth_client(owner, organization)

    response = client.post("/api/v1/meetings/calendars", {"provider": "google"}, format="json")

    assert response.status_code == 400
    assert "app registration" in str(response.json())
    assert CalendarConnection.all_objects.count() == 0


def test_the_status_cannot_be_moved_by_a_plain_patch(
    auth_client: Any, owner: Any, organization: Any, link: BookingLink
) -> None:
    """Recording what happened is a person's act and stamps who said so."""
    result = meeting_services.book(
        link=link, starts_at=real_slots(link, 1)[0], guest_email="a@guest.example"
    )
    client = auth_client(owner, organization)

    response = client.patch(
        f"/api/v1/meetings/{result.meeting.public_id}", {"status": "held"}, format="json"
    )

    result.meeting.refresh_from_db()
    assert response.status_code == 200
    assert result.meeting.status == MeetingStatus.SCHEDULED


def test_recording_an_outcome_through_the_api_stamps_who_said_so(
    auth_client: Any, owner: Any, organization: Any, link: BookingLink
) -> None:
    result = meeting_services.book(
        link=link, starts_at=real_slots(link, 1)[0], guest_email="a@guest.example"
    )
    client = auth_client(owner, organization)

    response = client.post(
        f"/api/v1/meetings/{result.meeting.public_id}/outcome",
        {"status": "held", "note": "Good call."},
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["status"] == "held"
    assert response.json()["outcome_is_known"] is True
    result.meeting.refresh_from_db()
    assert result.meeting.outcome_set_by_id == owner.pk


def test_an_invented_outcome_is_refused(
    auth_client: Any, owner: Any, organization: Any, link: BookingLink
) -> None:
    result = meeting_services.book(
        link=link, starts_at=real_slots(link, 1)[0], guest_email="a@guest.example"
    )
    client = auth_client(owner, organization)

    response = client.post(
        f"/api/v1/meetings/{result.meeting.public_id}/outcome",
        {"status": "probably_went_fine"},
        format="json",
    )

    assert response.status_code == 400


def test_the_reminders_endpoint_surfaces_a_block(
    auth_client: Any, owner: Any, organization: Any, link: BookingLink
) -> None:
    result = meeting_services.book(
        link=link, starts_at=real_slots(link, 1)[0], guest_email="gone@guest.example"
    )
    compliance_services.suppress(
        organization=organization, address="gone@guest.example", reason="unsubscribed"
    )
    meeting_services.send_due_reminders(
        organization=organization, now=result.meeting.starts_at - timedelta(minutes=59)
    )
    client = auth_client(owner, organization)

    body = client.get(f"/api/v1/meetings/{result.meeting.public_id}/reminders").json()

    blocked = [row for row in body if row["status"] == ReminderStatus.BLOCKED]
    assert blocked
    assert blocked[0]["detail"]


def test_a_webhook_with_a_bad_signature_is_a_401(
    api_client: Any, organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    connection = connect_calendar(organization=organization, user=owner, link=link)
    body = calendly_body(when=at(1, 10, base=monday), email="a@guest.example")

    response = api_client.post(
        f"/api/v1/meetings/webhooks/calendly/{connection.webhook_token}",
        data=body,
        content_type="application/json",
        HTTP_CALENDLY_WEBHOOK_SIGNATURE="v1=deadbeef",
    )

    assert response.status_code == 401
    assert Meeting.all_objects.count() == 0


def test_a_correctly_signed_webhook_books(
    api_client: Any, organization: Any, owner: Any, link: BookingLink, monday: Any
) -> None:
    connection = connect_calendar(organization=organization, user=owner, link=link)
    body = calendly_body(when=at(1, 10, base=monday), email="a@guest.example")

    response = api_client.post(
        f"/api/v1/meetings/webhooks/calendly/{connection.webhook_token}",
        data=body,
        content_type="application/json",
        HTTP_CALENDLY_WEBHOOK_SIGNATURE=f"v1={signed(body)}",
    )

    assert response.status_code == 200
    assert Meeting.all_objects.count() == 1


@pytest.mark.tenancy
def test_one_organization_cannot_see_or_touch_another_ones_meetings(
    auth_client: Any,
    organization: Any,
    other_organization: Any,
    link: BookingLink,
    monday: Any,
) -> None:
    result = meeting_services.book(
        link=link, starts_at=at(1, 10, base=monday), guest_email="a@guest.example", now=monday
    )
    client = auth_client(other_organization.created_by, other_organization)

    listed = client.get("/api/v1/meetings")
    cancelled = client.post(
        f"/api/v1/meetings/{result.meeting.public_id}/cancel", {}, format="json"
    )

    assert listed.json()["count"] == 0
    assert cancelled.status_code == 404
    result.meeting.refresh_from_db()
    assert result.meeting.status == MeetingStatus.SCHEDULED


def test_a_viewer_can_read_the_diary_and_not_change_it(
    auth_client: Any, make_member: Any, organization: Any, link: BookingLink, monday: Any
) -> None:
    from apps.organizations.roles import Role

    result = meeting_services.book(
        link=link, starts_at=at(1, 10, base=monday), guest_email="a@guest.example", now=monday
    )
    member = make_member(organization=organization, role=Role.VIEWER)
    client = auth_client(member.user, organization)

    readable = client.get("/api/v1/meetings")
    written = client.post(
        f"/api/v1/meetings/{result.meeting.public_id}/outcome",
        {"status": "held"},
        format="json",
    )

    assert readable.status_code == 200
    assert written.status_code == 403
