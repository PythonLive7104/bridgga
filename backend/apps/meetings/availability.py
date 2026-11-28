"""Which slots are free, and how sure we are (PRD section 45).

The cardinal failure of a booking tool is double-booking the person it works
for: they look incompetent, in front of a stranger, because of software. Every
decision in this module is downstream of avoiding that, and of being honest
when it cannot be avoided.

## Three tiers of certainty, and they are never conflated

1. **A meeting we booked.** We hold the row. Certain.
2. **A busy block from a fresh calendar sync.** Checked, within the sync's
   age. Good.
3. **No calendar, or a stale one.** Unknown. The slots offered are the
   organizer's *declared* hours, and every surface says so.

``Availability.checked`` carries which of these applied, and every caller --
the booking page, the API, the app -- renders a different sentence for each.
Collapsing them into a single list of "free" slots would be asserting the
third as if it were the first.

## The check runs twice, and the second one is the real one

A slot list is stale the moment it is rendered. Two people can be looking at
the same page; the organizer can accept something in Outlook while a stranger
decides. So ``slots()`` is for display and ``can_book()`` is the gate, and
they share the same conflict logic so they cannot drift.

The second check happens inside the booking transaction with the conflicting
meetings locked, which is what makes two simultaneous bookings for the same
slot impossible rather than unlikely.

## Notice and horizon are limits, not suggestions

Without a minimum notice a booking link is a way for a stranger to put
something in somebody's diary in nine minutes. Without a horizon it is a way
to put something there in 2031.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.utils import timezone

from apps.common.tenancy import tenant_context
from apps.meetings.models import (
    LIVE_STATUSES,
    BookingLink,
    BusyBlock,
    Meeting,
    combine,
)

#: What was consulted to decide a slot was free.
CHECKED_CALENDAR = "calendar"
CHECKED_OUR_BOOKINGS = "our_bookings"

#: Why a calendar was not consulted. Shown to the organizer, never to the
#: guest -- "their calendar sync is broken" is not a stranger's business.
NO_CALENDAR = "no calendar is connected to this link"
STALE_CALENDAR = "the connected calendar has not synced recently enough to rely on"
PAUSED_CALENDAR = "the connected calendar is paused"


@dataclass(frozen=True, slots=True)
class Slot:
    starts_at: datetime
    ends_at: datetime

    def overlaps(self, other_start: datetime, other_end: datetime) -> bool:
        return self.starts_at < other_end and other_start < self.ends_at

    def as_dict(self, zone: Any) -> dict[str, Any]:
        local = self.starts_at.astimezone(zone)
        return {
            "starts_at": self.starts_at.isoformat(),
            "ends_at": self.ends_at.isoformat(),
            "local_date": local.date().isoformat(),
            "local_time": local.strftime("%H:%M"),
        }


@dataclass
class Availability:
    """Slots, and the honest account of what was checked to produce them."""

    slots: list[Slot] = field(default_factory=list)
    #: ``CHECKED_CALENDAR`` or ``CHECKED_OUR_BOOKINGS``. Never both and never
    #: absent: something was always consulted, even if only our own rows.
    checked: str = CHECKED_OUR_BOOKINGS
    #: Why the calendar was not consulted, where it was not.
    unverified_because: str = ""
    timezone_name: str = "UTC"

    @property
    def verified(self) -> bool:
        return self.checked == CHECKED_CALENDAR

    @property
    def claim(self) -> str:
        """One sentence a screen can print without overstating anything."""
        if self.verified:
            return "These times are free in the organiser's calendar."
        return (
            "These are the organiser's stated working hours. They have not "
            "been checked against a calendar, so a time may still be taken."
        )

    def as_dict(self) -> dict[str, Any]:
        zone = ZoneInfo(self.timezone_name)
        return {
            "slots": [slot.as_dict(zone) for slot in self.slots],
            "timezone": self.timezone_name,
            "verified": self.verified,
            "checked": self.checked,
            "claim": self.claim,
        }


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except Exception:
        # A bad zone must not take down a public page. UTC is wrong by hours
        # and readable; a 500 is wrong by everything.
        return ZoneInfo("UTC")


def window(link: BookingLink, *, now: datetime | None = None) -> tuple[datetime, datetime]:
    """The earliest and latest a guest may book, as absolute times."""
    now = now or timezone.now()
    earliest = now + timedelta(hours=link.min_notice_hours)
    latest = now + timedelta(days=link.max_days_ahead)
    return earliest, latest


def candidate_slots(
    link: BookingLink, *, now: datetime | None = None, zone: ZoneInfo | None = None
) -> list[Slot]:
    """Every slot the declared hours allow, before anything is subtracted.

    Walked day by day in the organizer's own zone rather than by adding
    fixed intervals to a UTC instant: a daylight-saving change moves 09:00
    local by an hour, and a link that silently started offering 08:00 in
    November would be a bug nobody could reproduce in July.
    """
    zone = zone or _zone(link.timezone_name)
    earliest, latest = window(link, now=now)
    step = timedelta(minutes=link.slot_minutes)
    length = timedelta(minutes=link.duration_minutes)
    allowed_days = set(link.available_days or [])

    slots: list[Slot] = []
    day: date = earliest.astimezone(zone).date()
    last_day: date = latest.astimezone(zone).date()

    while day <= last_day:
        if day.weekday() in allowed_days:
            cursor = combine(day, link.available_from, zone)
            closes = combine(day, link.available_to, zone)
            while cursor + length <= closes:
                if earliest <= cursor and cursor + length <= latest:
                    slots.append(Slot(starts_at=cursor, ends_at=cursor + length))
                cursor += step
        day += timedelta(days=1)

    return slots


def _conflict_filter(*, link: BookingLink, start: datetime, end: datetime) -> Q:
    """Meetings on this organizer's diary that overlap ``start``-``end``.

    Scoped to the organizer rather than the booking link: somebody with
    three links has one diary, and two of their links offering the same
    eleven o'clock is the most obvious way to double-book them.
    """
    return Q(
        organizer=link.owner,
        status__in=LIVE_STATUSES,
        starts_at__lt=end,
        ends_at__gt=start,
    )


def booked_blocks(
    *, link: BookingLink, start: datetime, end: datetime, lock: bool = False
) -> list[tuple[datetime, datetime]]:
    """Times already taken by meetings this product booked. Always certain."""
    rows = Meeting.all_objects.filter(
        _conflict_filter(link=link, start=start, end=end),
        organization=link.organization,
    )
    if lock:
        # Inside the booking transaction. Two simultaneous bookings for the
        # same slot both pass a read-only check; only a lock makes the
        # second one wait and then see the first.
        rows = rows.select_for_update()
    return [(row.starts_at, row.ends_at) for row in rows.only("starts_at", "ends_at")]


def calendar_blocks(
    *, link: BookingLink, start: datetime, end: datetime
) -> tuple[list[tuple[datetime, datetime]], str]:
    """Busy times from the connected calendar, and why there are none.

    Returns ``(blocks, reason_unverified)``. A non-empty reason means the
    calendar was *not* consulted, which is a different thing from it being
    consulted and finding nothing.
    """
    connection = link.calendar
    if connection is None:
        return [], NO_CALENDAR
    if not connection.is_usable:
        return [], PAUSED_CALENDAR
    if not connection.is_fresh:
        return [], STALE_CALENDAR

    rows = BusyBlock.all_objects.filter(
        connection=connection,
        organization=link.organization,
        starts_at__lt=end,
        ends_at__gt=start,
    ).only("starts_at", "ends_at")
    return [(row.starts_at, row.ends_at) for row in rows], ""


def available(link: BookingLink, *, now: datetime | None = None, limit: int = 200) -> Availability:
    """The slots a guest may be offered, and what was checked to say so."""
    zone = _zone(link.timezone_name)
    candidates = candidate_slots(link, now=now, zone=zone)

    result = Availability(timezone_name=link.timezone_name)
    if not candidates:
        return result

    start = min(slot.starts_at for slot in candidates)
    end = max(slot.ends_at for slot in candidates)

    with tenant_context(organization=link.organization):
        taken = booked_blocks(link=link, start=start, end=end)
        from_calendar, unverified = calendar_blocks(link=link, start=start, end=end)

    result.unverified_because = unverified
    result.checked = CHECKED_OUR_BOOKINGS if unverified else CHECKED_CALENDAR

    blocks = taken + from_calendar
    result.slots = [
        slot
        for slot in candidates
        if not any(slot.overlaps(block_start, block_end) for block_start, block_end in blocks)
    ][:limit]
    return result


@dataclass
class Verdict:
    """Whether one specific time may be booked, and why not."""

    ok: bool
    reason: str = ""
    #: Whether a calendar was consulted. Stored on the meeting, because it
    #: cannot be reconstructed later: the connection may be fresh now and
    #: was not when this was booked.
    calendar_checked: bool = False


def can_book(
    *,
    link: BookingLink,
    starts_at: datetime,
    now: datetime | None = None,
    lock: bool = False,
) -> Verdict:
    """The gate. Shares its conflict logic with ``available`` by construction.

    Called again inside the booking transaction with ``lock=True``. The
    display-time check is a courtesy; this is the one that has to be right.
    """
    now = now or timezone.now()
    zone = _zone(link.timezone_name)
    ends_at = starts_at + timedelta(minutes=link.duration_minutes)

    if not link.is_active:
        return Verdict(False, "This booking link is no longer taking bookings.")

    earliest, latest = window(link, now=now)
    if starts_at < earliest:
        return Verdict(
            False,
            f"That is sooner than {link.min_notice_hours} hours' notice. Pick a later time.",
        )
    if ends_at > latest:
        return Verdict(
            False, f"That is more than {link.max_days_ahead} days ahead. Pick a nearer time."
        )

    local = starts_at.astimezone(zone)
    if local.weekday() not in set(link.available_days or []):
        return Verdict(False, "The organiser does not take meetings on that day.")

    opens = combine(local.date(), link.available_from, zone)
    closes = combine(local.date(), link.available_to, zone)
    if local < opens or starts_at + timedelta(minutes=link.duration_minutes) > closes:
        return Verdict(False, "That is outside the organiser's hours.")

    taken = booked_blocks(link=link, start=starts_at, end=ends_at, lock=lock)
    if taken:
        return Verdict(False, "Somebody booked that time. Pick another.")

    from_calendar, unverified = calendar_blocks(link=link, start=starts_at, end=ends_at)
    if from_calendar:
        return Verdict(False, "The organiser is busy then. Pick another time.")

    # Not an error. The booking goes ahead on declared hours, and the meeting
    # records that no calendar backed it -- which is what lets a later
    # double-booking be explained rather than merely apologised for.
    return Verdict(True, calendar_checked=not unverified)


__all__ = [
    "CHECKED_CALENDAR",
    "CHECKED_OUR_BOOKINGS",
    "NO_CALENDAR",
    "PAUSED_CALENDAR",
    "STALE_CALENDAR",
    "Availability",
    "Slot",
    "Verdict",
    "available",
    "booked_blocks",
    "calendar_blocks",
    "can_book",
    "candidate_slots",
    "window",
]
