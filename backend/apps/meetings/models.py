"""Meetings, booking links and calendar connections (PRD section 45).

Section 45 asks for four integrations -- Google Calendar, Microsoft Calendar,
Calendly, Cal.com -- and five capabilities: meeting links, availability,
booking, reminders, meeting status and opportunity association.

Three decisions shape everything here.

## An unchecked slot is not a free slot

The cardinal failure of a booking tool is double-booking the person it works
for. They look incompetent, in front of a stranger, because of software.

So availability is never asserted beyond what was actually checked.
``CalendarConnection`` exists to make that checkable, and where one is absent
or stale the product still offers the organizer's **declared** working hours
-- which is useful -- while saying on the booking page and in the app that
nothing was checked against a calendar. Those are different claims and the
product makes the difference visible rather than quietly presenting the
weaker one as the stronger.

The same reasoning is why the conflict check runs **again at booking time**.
A slot list is stale the moment it is rendered: two people can be looking at
the same page.

## A meeting's outcome is not inferred from the clock

When the end time passes, the status does not become "held". Nobody knows
whether it happened -- a no-show and a two-hour deep dive look identical to a
timestamp. The status becomes ``awaiting_outcome`` and a person says which.

Section 8.9's rule again: an unmeasured thing is reported as unmeasured. A
CRM that marks meetings "completed" by clock is a CRM whose show-rate is
fiction, and show rate is the number that tells a team whether their
qualification is working.

## Two of the four integrations cannot be built yet, and say so

Google and Microsoft need an OAuth app registration that does not exist --
the same wall 3.2 hit for Gmail and Microsoft mailboxes. Rather than ship a
button that fails, those providers declare themselves unavailable and name
what is missing. Calendly and Cal.com authenticate with a personal access
token and push webhooks, so they work today, and the native booking page
needs no third party at all.
"""

from __future__ import annotations

import secrets
from datetime import date, datetime, time, timedelta
from typing import Any

from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.common.encryption import decrypt, encrypt
from apps.common.models import TenantOwnedModel


class CalendarProvider(models.TextChoices):
    """The four section 45 names, plus the absence of one.

    ``NONE`` is a real choice and not a placeholder: a team that books
    meetings and keeps its diary elsewhere still wants a booking link, and
    the product's job is to be honest that it cannot see their calendar
    rather than to refuse.
    """

    NONE = "none", _("No calendar connected")
    GOOGLE = "google", _("Google Calendar")
    MICROSOFT = "microsoft", _("Microsoft Calendar")
    CALENDLY = "calendly", _("Calendly")
    CALCOM = "calcom", _("Cal.com")


#: Providers that need an OAuth app registration this project does not have.
#: Declared here rather than discovered at connect time, so the UI can say
#: what is missing instead of showing a button that fails.
#:
#: Same wall as ``messaging.models.OAUTH_PROVIDERS``. When the registrations
#: exist, this set empties and nothing else changes.
NEEDS_APP_REGISTRATION = frozenset({CalendarProvider.GOOGLE, CalendarProvider.MICROSOFT})

#: Providers that authenticate with a token the customer pastes in, and push
#: events to a webhook. Buildable today.
TOKEN_PROVIDERS = frozenset({CalendarProvider.CALENDLY, CalendarProvider.CALCOM})


class ConnectionStatus(models.TextChoices):
    #: Created, nothing has proved it works. The same rule as 3.2: a
    #: connection is connected only when something proved it.
    PENDING = "pending", _("Not verified")
    CONNECTED = "connected", _("Connected")
    ERROR = "error", _("Not working")
    #: Deliberately switched off. Availability falls back to declared hours
    #: and says so, rather than silently going stale.
    PAUSED = "paused", _("Paused")


class CalendarConnection(TenantOwnedModel):
    """One calendar the product can read, or admit it cannot."""

    user = models.ForeignKey(
        "accounts.User",
        verbose_name=_("owner"),
        on_delete=models.CASCADE,
        related_name="calendar_connections",
    )
    provider = models.CharField(_("provider"), max_length=16, choices=CalendarProvider.choices)
    status = models.CharField(
        _("status"),
        max_length=12,
        choices=ConnectionStatus.choices,
        default=ConnectionStatus.PENDING,
    )
    #: What the provider calls this calendar. Shown so somebody with six
    #: calendars knows which one the product is reading.
    calendar_name = models.CharField(_("calendar"), max_length=200, blank=True)
    external_id = models.CharField(_("external id"), max_length=255, blank=True)

    # Text, not binary: ``encrypt`` returns a prefixed base64 string, the
    # same shape ``MailboxConnection`` stores. A BinaryField here fails at
    # save time with a memoryview error that names neither field nor cause.
    secret_encrypted = models.TextField(_("credential"), blank=True)
    webhook_secret_encrypted = models.TextField(_("webhook secret"), blank=True)
    #: In the URL a third party posts to. An identifier, not a secret: the
    #: signature is what authenticates an event.
    webhook_token = models.CharField(_("webhook token"), max_length=64, blank=True, db_index=True)

    #: When busy times were last read. Availability that rests on a sync
    #: older than ``STALE_AFTER`` is reported as unverified rather than
    #: trusted -- "we looked last Tuesday" is not "they are free".
    synced_at = models.DateTimeField(_("last synced"), null=True, blank=True)
    last_error = models.CharField(_("last error"), max_length=300, blank=True)

    class Meta:
        verbose_name = _("calendar connection")
        verbose_name_plural = _("calendar connections")
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "user", "provider"],
                name="one_calendar_per_user_per_provider",
            )
        ]

    def __str__(self) -> str:
        return f"{self.get_provider_display()} for {self.user}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self.webhook_token:
            self.webhook_token = secrets.token_urlsafe(24)
        super().save(*args, **kwargs)

    # --- credentials ------------------------------------------------------

    def set_secret(self, value: str) -> None:
        self.secret_encrypted = encrypt(value or "")

    def get_secret(self) -> str:
        return decrypt(self.secret_encrypted)

    @property
    def has_secret(self) -> bool:
        return bool(self.secret_encrypted)

    def set_webhook_secret(self, value: str) -> None:
        self.webhook_secret_encrypted = encrypt(value or "")

    def get_webhook_secret(self) -> str:
        return decrypt(self.webhook_secret_encrypted)

    # --- what may be claimed from it -------------------------------------

    #: Beyond this, a sync is too old to assert somebody is free. Twelve
    #: hours is a working day: a meeting booked this morning into a calendar
    #: synced last night is the exact collision this guards.
    STALE_AFTER = timedelta(hours=12)

    @property
    def is_usable(self) -> bool:
        return self.status == ConnectionStatus.CONNECTED and self.has_secret

    @property
    def is_fresh(self) -> bool:
        """Whether its busy times are recent enough to rely on."""
        if not self.is_usable or self.synced_at is None:
            return False
        return (timezone.now() - self.synced_at) <= self.STALE_AFTER

    @property
    def needs_app_registration(self) -> bool:
        return self.provider in NEEDS_APP_REGISTRATION


class BusyBlock(TenantOwnedModel):
    """A period a connected calendar says the organizer is busy.

    Times only -- never a title, an attendee or a description. The product
    needs to know *that* somebody is busy to avoid booking over them; it has
    no business holding the content of their private diary, and a breach of
    this table should expose nothing but a shape.
    """

    connection = models.ForeignKey(
        CalendarConnection,
        verbose_name=_("connection"),
        on_delete=models.CASCADE,
        related_name="busy",
    )
    starts_at = models.DateTimeField(_("from"), db_index=True)
    ends_at = models.DateTimeField(_("to"))
    #: The provider's id for the event, so a re-sync updates rather than
    #: duplicates.
    external_id = models.CharField(_("external id"), max_length=255, blank=True)

    class Meta:
        verbose_name = _("busy block")
        verbose_name_plural = _("busy blocks")
        ordering = ["starts_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "external_id"],
                condition=~Q(external_id=""),
                name="one_busy_block_per_external_event",
            ),
            models.CheckConstraint(
                condition=Q(ends_at__gt=models.F("starts_at")),
                name="busy_block_ends_after_it_starts",
            ),
        ]
        indexes = [
            models.Index(fields=["connection", "starts_at", "ends_at"], name="busy_window_idx"),
        ]

    def __str__(self) -> str:
        return f"busy {self.starts_at:%d %b %H:%M}-{self.ends_at:%H:%M}"


class BookingLink(TenantOwnedModel):
    """A bookable meeting type with a public URL (PRD section 45).

    The declared availability lives here as weekdays plus a window, matching
    ``MailboxConnection``'s send window rather than inventing a second shape
    for the same idea.
    """

    owner = models.ForeignKey(
        "accounts.User",
        verbose_name=_("owner"),
        on_delete=models.CASCADE,
        related_name="booking_links",
    )
    #: Read, when there is one, to check the owner is actually free. Null
    #: means the slots are declared hours and the page says so.
    calendar = models.ForeignKey(
        CalendarConnection,
        verbose_name=_("calendar"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="booking_links",
    )
    #: Where a confirmation and the reminders are sent from. PROTECT: a
    #: mailbox with live booking links should not vanish under them.
    mailbox = models.ForeignKey(
        "messaging.MailboxConnection",
        verbose_name=_("send from"),
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="booking_links",
    )

    title = models.CharField(_("title"), max_length=120)
    #: The public URL is /book/<slug>. Unique per organization, not globally:
    #: two customers may both want "intro".
    slug = models.SlugField(_("slug"), max_length=80)
    description = models.TextField(_("description"), blank=True)

    duration_minutes = models.PositiveSmallIntegerField(_("length"), default=30)
    #: Dead time kept after a meeting, so a day does not become a wall of
    #: back-to-back calls with no room to write anything down.
    buffer_minutes = models.PositiveSmallIntegerField(_("buffer after"), default=10)
    #: How soon somebody may book. Without it, a link is a way for a stranger
    #: to put something in your diary in nine minutes.
    min_notice_hours = models.PositiveSmallIntegerField(_("shortest notice"), default=12)
    max_days_ahead = models.PositiveSmallIntegerField(_("furthest ahead"), default=30)

    timezone_name = models.CharField(_("timezone"), max_length=64, default="UTC")
    available_days = models.JSONField(_("days"), default=list, blank=True)
    available_from = models.TimeField(_("from"), default=time(9, 0))
    available_to = models.TimeField(_("to"), default=time(17, 0))

    #: Minutes before the start at which to remind. Several, because "the day
    #: before" and "in an hour" do different jobs.
    reminder_offsets = models.JSONField(_("remind at"), default=list, blank=True)

    location = models.CharField(
        _("where"),
        max_length=300,
        blank=True,
        help_text=_("A video link, a phone number, or an address. Sent with the confirmation."),
    )
    is_active = models.BooleanField(_("active"), default=True)

    class Meta:
        verbose_name = _("booking link")
        verbose_name_plural = _("booking links")
        ordering = ["title"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "slug"], name="one_booking_slug_per_organization"
            ),
            models.CheckConstraint(
                condition=Q(duration_minutes__gte=5, duration_minutes__lte=480),
                name="booking_duration_is_sane",
            ),
            models.CheckConstraint(
                condition=Q(available_to__gt=models.F("available_from")),
                name="booking_window_ends_after_it_starts",
            ),
        ]

    def __str__(self) -> str:
        return self.title

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self.available_days:
            self.available_days = [0, 1, 2, 3, 4]
        if not self.reminder_offsets:
            # A day before, and an hour before. The first is when somebody
            # can still move their day around; the second is when they
            # actually need to open the link.
            self.reminder_offsets = [1440, 60]
        super().save(*args, **kwargs)

    @property
    def slot_minutes(self) -> int:
        """How far apart slot starts are. Length plus the buffer."""
        return self.duration_minutes + self.buffer_minutes

    @property
    def checks_a_calendar(self) -> bool:
        """Whether the slots this link offers were checked against a diary.

        The single most important property on this model. Everything that
        shows availability reads it, and shows a different sentence either
        way.
        """
        return self.calendar is not None and self.calendar.is_fresh


class MeetingStatus(models.TextChoices):
    """Where a meeting stands.

    ``AWAITING_OUTCOME`` is the one that would be missing from a naive
    version, and it is the important one: when the end time passes nobody
    knows whether the meeting happened, and a status that said "held" would
    make the show rate fiction.
    """

    SCHEDULED = "scheduled", _("Scheduled")
    #: The time has passed and nobody has said what happened.
    AWAITING_OUTCOME = "awaiting_outcome", _("Did this happen?")
    HELD = "held", _("Held")
    NO_SHOW = "no_show", _("They did not come")
    CANCELLED = "cancelled", _("Cancelled")
    #: Kept rather than deleted, pointing at the meeting that replaced it, so
    #: "they moved it twice" is answerable.
    RESCHEDULED = "rescheduled", _("Moved")


#: Statuses where the meeting is still going to happen as far as anybody knows.
LIVE_STATUSES = frozenset({MeetingStatus.SCHEDULED, MeetingStatus.AWAITING_OUTCOME})

#: Statuses a person set deliberately. A machine never writes one of these.
DECIDED_STATUSES = frozenset({MeetingStatus.HELD, MeetingStatus.NO_SHOW, MeetingStatus.CANCELLED})


class MeetingSource(models.TextChoices):
    #: Booked on our own page. The only path that needs no third party.
    NATIVE = "native", _("Booked here")
    CALENDLY = "calendly", _("Calendly")
    CALCOM = "calcom", _("Cal.com")
    GOOGLE = "google", _("Google Calendar")
    MICROSOFT = "microsoft", _("Microsoft Calendar")
    MANUAL = "manual", _("Added by hand")


class Meeting(TenantOwnedModel):
    """One scheduled conversation."""

    booking_link = models.ForeignKey(
        BookingLink,
        verbose_name=_("booking link"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="meetings",
    )
    organizer = models.ForeignKey(
        "accounts.User",
        verbose_name=_("organizer"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="meetings",
    )

    person = models.ForeignKey(
        "contacts.Person",
        verbose_name=_("with"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="meetings",
    )
    company = models.ForeignKey(
        "companies.Company",
        verbose_name=_("company"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="meetings",
    )
    #: Section 45's "opportunity association". A link, never a lever: booking
    #: a meeting does not move a deal's stage, for the same reason a reply
    #: label does not (ADR 0020, ADR 0021).
    opportunity = models.ForeignKey(
        "pipeline.Opportunity",
        verbose_name=_("opportunity"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="meetings",
    )
    conversation = models.ForeignKey(
        "messaging.Conversation",
        verbose_name=_("conversation"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="meetings",
    )
    #: Kept so section 46 can answer "which campaigns produce meetings?"
    #: after the campaign itself is gone.
    campaign = models.ForeignKey(
        "campaigns.Campaign",
        verbose_name=_("campaign"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="meetings",
    )

    #: Taken from the booking form, because the person booking is not always
    #: somebody already in the database.
    guest_name = models.CharField(_("name"), max_length=200, blank=True)
    guest_email = models.EmailField(_("email"), max_length=254, db_index=True)
    guest_note = models.TextField(_("what they said"), blank=True)

    starts_at = models.DateTimeField(_("starts"), db_index=True)
    ends_at = models.DateTimeField(_("ends"))
    #: The zone the guest picked it in, kept so a confirmation reads in their
    #: time rather than the organizer's.
    timezone_name = models.CharField(_("timezone"), max_length=64, default="UTC")
    location = models.CharField(_("where"), max_length=300, blank=True)

    status = models.CharField(
        _("status"),
        max_length=20,
        choices=MeetingStatus.choices,
        default=MeetingStatus.SCHEDULED,
        db_index=True,
    )
    source = models.CharField(
        _("source"), max_length=16, choices=MeetingSource.choices, default=MeetingSource.NATIVE
    )
    external_id = models.CharField(_("external id"), max_length=255, blank=True)

    #: Whether a calendar was actually checked when this was booked. Recorded
    #: at the time, because it cannot be reconstructed: the connection may be
    #: fresh now and was not then. It is what lets a double-booking be
    #: explained rather than merely apologised for.
    calendar_was_checked = models.BooleanField(_("calendar checked"), default=False)

    #: Who said what happened, and when. Never written by a clock.
    outcome_set_by = models.ForeignKey(
        "accounts.User",
        verbose_name=_("outcome set by"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="meeting_outcomes",
    )
    outcome_set_at = models.DateTimeField(_("outcome set at"), null=True, blank=True)
    outcome_note = models.CharField(_("note"), max_length=300, blank=True)

    cancelled_at = models.DateTimeField(_("cancelled at"), null=True, blank=True)
    cancel_reason = models.CharField(_("reason"), max_length=300, blank=True)
    #: Where a moved meeting went. One hop, so "they moved it twice" reads as
    #: a chain rather than a mystery.
    rescheduled_to = models.OneToOneField(
        "self",
        verbose_name=_("moved to"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="rescheduled_from",
    )

    class Meta:
        verbose_name = _("meeting")
        verbose_name_plural = _("meetings")
        ordering = ["-starts_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_at__gt=models.F("starts_at")),
                name="meeting_ends_after_it_starts",
            ),
            models.UniqueConstraint(
                fields=["organization", "source", "external_id"],
                condition=~Q(external_id=""),
                name="one_meeting_per_external_event",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status", "starts_at"], name="meeting_diary_idx"),
            models.Index(fields=["organization", "organizer", "starts_at"], name="meeting_who_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.guest_email} at {self.starts_at:%d %b %H:%M}"

    @property
    def is_live(self) -> bool:
        return self.status in LIVE_STATUSES

    @property
    def is_over(self) -> bool:
        return self.ends_at <= timezone.now()

    @property
    def outcome_is_known(self) -> bool:
        """Whether a person has said what happened.

        False for a meeting whose time has passed and which nobody has
        marked. That is the honest state and the reason ``AWAITING_OUTCOME``
        exists.
        """
        return self.status in {MeetingStatus.HELD, MeetingStatus.NO_SHOW}

    @property
    def duration_minutes(self) -> int:
        return int((self.ends_at - self.starts_at).total_seconds() // 60)


class ReminderStatus(models.TextChoices):
    PENDING = "pending", _("Not sent yet")
    SENT = "sent", _("Sent")
    #: The compliance guard refused it. Recorded and surfaced rather than
    #: swallowed, because the organizer needs to know the guest was not told.
    BLOCKED = "blocked", _("Not sent -- blocked")
    FAILED = "failed", _("Failed")
    #: The meeting moved or was called off before this was due.
    CANCELLED = "cancelled", _("No longer needed")


class MeetingReminder(TenantOwnedModel):
    """One reminder owed for one meeting.

    A row per reminder rather than a timestamp per meeting, for the same
    reason ``Message`` is a row: the sender runs every few minutes, and the
    only reliable way not to send twice is a unique row it can claim.
    """

    meeting = models.ForeignKey(
        Meeting,
        verbose_name=_("meeting"),
        on_delete=models.CASCADE,
        related_name="reminders",
    )
    minutes_before = models.PositiveIntegerField(_("minutes before"))
    due_at = models.DateTimeField(_("due"), db_index=True)
    status = models.CharField(
        _("status"),
        max_length=12,
        choices=ReminderStatus.choices,
        default=ReminderStatus.PENDING,
    )
    sent_at = models.DateTimeField(_("sent at"), null=True, blank=True)
    #: Why it was not sent. A blocked reminder is a thing the organizer has
    #: to be able to see, not a silence.
    detail = models.CharField(_("detail"), max_length=300, blank=True)

    class Meta:
        verbose_name = _("meeting reminder")
        verbose_name_plural = _("meeting reminders")
        ordering = ["due_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["meeting", "minutes_before"],
                name="one_reminder_per_offset_per_meeting",
            )
        ]
        indexes = [
            models.Index(fields=["status", "due_at"], name="reminder_due_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.minutes_before}m before {self.meeting}"


def weekday_name(index: int) -> str:
    return (date(2024, 1, 1) + timedelta(days=index)).strftime("%A")


def combine(day: date, at: time, zone: Any) -> datetime:
    """A local date and time as an aware datetime in ``zone``."""
    return datetime.combine(day, at).replace(tzinfo=zone)


__all__ = [
    "DECIDED_STATUSES",
    "LIVE_STATUSES",
    "NEEDS_APP_REGISTRATION",
    "TOKEN_PROVIDERS",
    "BookingLink",
    "BusyBlock",
    "CalendarConnection",
    "CalendarProvider",
    "ConnectionStatus",
    "Meeting",
    "MeetingReminder",
    "MeetingSource",
    "MeetingStatus",
    "ReminderStatus",
    "combine",
    "weekday_name",
]
