"""The four calendar integrations section 45 names, and which exist.

Two of them cannot be built here, and the product says so rather than
shipping a button that fails.

| Provider  | How it authenticates          | State |
|-----------|-------------------------------|-------|
| Calendly  | personal access token + webhook | works |
| Cal.com   | API key + webhook               | works |
| Google    | OAuth app registration          | **absent** |
| Microsoft | OAuth app registration          | **absent** |

The same wall 3.2 hit for Gmail and Microsoft mailboxes: an OAuth client id
and secret are issued to a verified application, the verification needs a
privacy policy at a real domain and a security review, and neither exists
until Gate U deploys something. Writing a connect button that redirects to a
Google error page would be worse than the honest absence, because the person
clicking it would conclude the product is broken rather than unfinished.

``describe()`` is what the UI reads. Nothing calls a provider to find out
whether it can be used.

## What a provider is for

Reading busy times, and nothing else. ``BusyBlock`` holds periods, never
titles or attendees -- see its docstring. A provider that returned event
subjects would be handing this product somebody's private diary in exchange
for a feature it does not need.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import httpx
import structlog

from apps.meetings.models import CalendarProvider

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Busy:
    """One period somebody is not free. Times only, by design."""

    starts_at: datetime
    ends_at: datetime
    external_id: str = ""


@dataclass(frozen=True, slots=True)
class Capability:
    """What a provider can do here, and what is missing where it cannot."""

    provider: str
    label: str
    #: Whether a customer can connect it today.
    available: bool
    #: Whether it can report busy times, which is what availability needs.
    reads_busy_times: bool
    #: Whether it pushes bookings to us.
    sends_bookings: bool
    how_to_connect: str
    #: Named, specifically, when ``available`` is False. "Coming soon" is
    #: not an explanation and invites the same question every week.
    blocked_by: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "label": self.label,
            "available": self.available,
            "reads_busy_times": self.reads_busy_times,
            "sends_bookings": self.sends_bookings,
            "how_to_connect": self.how_to_connect,
            "blocked_by": self.blocked_by,
        }


OAUTH_BLOCKER = (
    "An OAuth app registration, which needs a verified application at a public "
    "domain. Nothing is deployed yet, so the registration cannot be completed. "
    "Until then, connect Calendly or Cal.com, or use the booking page here."
)

CAPABILITIES: dict[str, Capability] = {
    CalendarProvider.CALENDLY: Capability(
        provider=CalendarProvider.CALENDLY,
        label="Calendly",
        available=True,
        reads_busy_times=False,
        sends_bookings=True,
        how_to_connect=(
            "Paste a personal access token, then add the webhook URL this page "
            "shows to your Calendly workspace."
        ),
    ),
    CalendarProvider.CALCOM: Capability(
        provider=CalendarProvider.CALCOM,
        label="Cal.com",
        available=True,
        reads_busy_times=False,
        sends_bookings=True,
        how_to_connect=(
            "Paste an API key, then add the webhook URL this page shows to your Cal.com account."
        ),
    ),
    CalendarProvider.GOOGLE: Capability(
        provider=CalendarProvider.GOOGLE,
        label="Google Calendar",
        available=False,
        reads_busy_times=True,
        sends_bookings=False,
        how_to_connect="Sign in with Google and choose a calendar.",
        blocked_by=OAUTH_BLOCKER,
    ),
    CalendarProvider.MICROSOFT: Capability(
        provider=CalendarProvider.MICROSOFT,
        label="Microsoft Calendar",
        available=False,
        reads_busy_times=True,
        sends_bookings=False,
        how_to_connect="Sign in with Microsoft and choose a calendar.",
        blocked_by=OAUTH_BLOCKER,
    ),
}


def describe(provider: str) -> Capability:
    """What a provider can do on *this* deployment.

    Google and Microsoft become available the moment their OAuth app is
    configured, so the answer is computed rather than frozen at import.
    """
    capability = CAPABILITIES[provider]
    if provider in {CalendarProvider.GOOGLE, CalendarProvider.MICROSOFT}:
        from apps.messaging import oauth

        if oauth.availability(oauth.CALENDAR)[provider]:
            return replace(
                capability,
                available=True,
                blocked_by="",
                how_to_connect="Sign in, and the product reads when you are busy. Nothing else.",
            )
    return capability


def catalogue() -> list[dict[str, Any]]:
    """Every provider with what it can do. Available ones first."""
    return [
        capability.as_dict()
        for capability in sorted(
            (describe(key) for key in CAPABILITIES),
            key=lambda item: (not item.available, item.label),
        )
    ]


class CalendarClient(Protocol):
    """Reads busy times for one connection."""

    name: str

    def busy(self, *, connection: Any, start: datetime, end: datetime) -> list[Busy]: ...


class UnavailableProvider:
    """A provider that cannot be reached, and says why.

    Raising with the reason rather than returning an empty list, because an
    empty list of busy times means "they are free" -- which is the one claim
    this module must never make by accident.
    """

    def __init__(self, provider: str) -> None:
        self.name = provider
        self._capability = CAPABILITIES[provider]

    def busy(self, *, connection: Any, start: datetime, end: datetime) -> list[Busy]:
        raise NotImplementedError(
            f"{self._capability.label} is not connected here. {self._capability.blocked_by}"
        )


class StubCalendar:
    """A calendar whose busy times a test hands over.

    Not a mock of a vendor's API -- it says nothing about whether the Google
    adapter works. It exists so that everything *around* a calendar -- slot
    arithmetic, staleness, the booking gate -- is testable without a network
    call or a credential.
    """

    name = "stub"

    def __init__(self, busy: list[Busy] | None = None) -> None:
        self._busy = list(busy or [])
        self.calls: list[tuple[datetime, datetime]] = []

    def busy(self, *, connection: Any, start: datetime, end: datetime) -> list[Busy]:
        self.calls.append((start, end))
        return [item for item in self._busy if item.starts_at < end and start < item.ends_at]


_TIME_FRACTION = re.compile(r"(\.\d{6})\d+")


def _parse_time(value: str) -> datetime:
    """An ISO time as an aware UTC datetime.

    Microsoft sends seven fractional digits and, with the UTC preference, no
    offset. Both are normalised here so nothing downstream has to know.
    """
    text = _TIME_FRACTION.sub(r"\1", value.strip())
    parsed = datetime.fromisoformat(text)
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _json(method: str, url: str, token: str, **kwargs: Any) -> dict[str, Any]:
    from apps.messaging.providers.base import MailboxAuthError, MailboxUnavailable

    try:
        response = httpx.request(
            method,
            url,
            headers={"Authorization": f"Bearer {token}", **kwargs.pop("headers", {})},
            timeout=15.0,
            **kwargs,
        )
    except httpx.HTTPError as exc:
        raise MailboxUnavailable(f"Could not reach the calendar provider: {exc}") from exc
    if response.status_code in (401, 403):
        raise MailboxAuthError("The calendar provider refused access. Reconnect this calendar.")
    if response.status_code >= 400:
        raise MailboxUnavailable(f"The calendar provider failed ({response.status_code}).")
    return response.json()


class GoogleCalendar:
    """Busy periods from Google's free/busy endpoint, which returns no event details."""

    name = "google"

    def busy(self, *, connection: Any, start: datetime, end: datetime) -> list[Busy]:
        from apps.messaging import oauth

        token = oauth.access_token(connection, oauth.CALENDAR)
        calendar_id = connection.external_id or "primary"
        body = _json(
            "POST",
            "https://www.googleapis.com/calendar/v3/freeBusy",
            token,
            json={
                "timeMin": start.astimezone(UTC).isoformat(),
                "timeMax": end.astimezone(UTC).isoformat(),
                "items": [{"id": calendar_id}],
            },
        )
        calendar = (body.get("calendars") or {}).get(calendar_id) or {}
        if calendar.get("errors"):
            raise NotImplementedError("Google could not read this calendar's busy times.")
        return [
            Busy(_parse_time(item["start"]), _parse_time(item["end"]))
            for item in calendar.get("busy", [])
        ]


class MicrosoftCalendar:
    """Busy periods from Microsoft Graph, selecting only times and status."""

    name = "microsoft"
    MAX_PAGES = 10
    #: Statuses that do not stop somebody taking a meeting.
    FREE = frozenset({"free", "workingElsewhere"})

    def busy(self, *, connection: Any, start: datetime, end: datetime) -> list[Busy]:
        from apps.messaging import oauth

        token = oauth.access_token(connection, oauth.CALENDAR)
        url: str | None = "https://graph.microsoft.com/v1.0/me/calendarView"
        params: dict[str, str] | None = {
            "startDateTime": start.astimezone(UTC).isoformat(),
            "endDateTime": end.astimezone(UTC).isoformat(),
            "$select": "start,end,showAs,isCancelled",
            "$top": "100",
        }
        found: list[Busy] = []
        for _ in range(self.MAX_PAGES):
            if url is None:
                break
            page = _json(
                "GET", url, token, params=params, headers={"Prefer": 'outlook.timezone="UTC"'}
            )
            for item in page.get("value", []):
                if item.get("isCancelled") or item.get("showAs") in self.FREE:
                    continue
                found.append(
                    Busy(
                        _parse_time(item["start"]["dateTime"]),
                        _parse_time(item["end"]["dateTime"]),
                    )
                )
            url, params = page.get("@odata.nextLink"), None
        else:
            # Ran out of pages with more to read. Claiming "free" on a partial
            # read is the one mistake this module must not make.
            if url is not None:
                raise NotImplementedError("This calendar has too many events to read safely.")
        return found


def client_for(provider: str) -> CalendarClient:
    """The adapter for a provider, or one that refuses and explains.

    Calendly and Cal.com push bookings rather than exposing a free/busy
    feed on their free tiers, so they have no busy reader either: a link
    connected to one of them offers declared hours and says so, and the
    bookings arrive by webhook.
    """
    if provider in {CalendarProvider.GOOGLE, CalendarProvider.MICROSOFT}:
        if describe(provider).available:
            return GoogleCalendar() if provider == CalendarProvider.GOOGLE else MicrosoftCalendar()
        return UnavailableProvider(provider)
    if provider in {CalendarProvider.CALENDLY, CalendarProvider.CALCOM}:
        return UnavailableProvider(provider)
    raise ValueError(f"No calendar client for {provider!r}.")


def sync_busy(
    *,
    connection: Any,
    client: CalendarClient | None = None,
    days: int = 60,
    now: datetime | None = None,
) -> int:
    """Refresh one connection's busy blocks. Returns how many are held.

    Replaces the window rather than merging it: an event deleted in the
    source calendar has to disappear here, and a merge leaves it blocking a
    slot for ever. The window is bounded by ``days`` so a sync never
    rewrites history.
    """
    from django.utils import timezone as django_timezone

    from apps.common.tenancy import tenant_context
    from apps.meetings.models import BusyBlock, ConnectionStatus
    from apps.messaging.providers.base import MailboxAuthError

    now = now or django_timezone.now()
    start, end = now, now + timedelta(days=days)
    client = client or client_for(connection.provider)

    try:
        blocks = client.busy(connection=connection, start=start, end=end)
    except MailboxAuthError as exc:
        # A revoked grant will not heal itself: say so on the connection.
        connection.status = ConnectionStatus.ERROR
        connection.last_error = str(exc)[:300]
        connection.save(update_fields=["status", "last_error", "updated_at"])
        raise
    except NotImplementedError as exc:
        connection.status = ConnectionStatus.ERROR
        connection.last_error = str(exc)[:300]
        connection.save(update_fields=["status", "last_error", "updated_at"])
        logger.info("calendar_sync_unavailable", provider=connection.provider)
        raise

    with tenant_context(organization=connection.organization):
        BusyBlock.objects.filter(
            connection=connection, starts_at__gte=start, starts_at__lt=end
        ).delete()
        BusyBlock.objects.bulk_create(
            [
                BusyBlock(
                    organization=connection.organization,
                    connection=connection,
                    starts_at=block.starts_at,
                    ends_at=block.ends_at,
                    external_id=block.external_id[:255],
                )
                for block in blocks
                if block.ends_at > block.starts_at
            ]
        )
        connection.synced_at = now
        connection.last_error = ""
        connection.status = ConnectionStatus.CONNECTED
        connection.save(update_fields=["synced_at", "last_error", "status", "updated_at"])

    return len(blocks)


__all__ = [
    "CAPABILITIES",
    "OAUTH_BLOCKER",
    "Busy",
    "CalendarClient",
    "Capability",
    "GoogleCalendar",
    "MicrosoftCalendar",
    "StubCalendar",
    "UnavailableProvider",
    "catalogue",
    "client_for",
    "describe",
    "sync_busy",
]
