"""Reading busy times from Google and Microsoft calendars (PRD section 45).

Provider HTTP is replaced throughout; nothing here has touched Google or
Microsoft. What is tested is our side: which scopes are asked for, that a
calendar is connected only after a first successful read, that a partial read
is never reported as "free", and that an auth failure is shown rather than
swallowed.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from django.core.cache import cache
from django.test import override_settings

from apps.common.tenancy import tenant_context
from apps.meetings import providers
from apps.meetings.models import BusyBlock, CalendarConnection, CalendarProvider, ConnectionStatus
from apps.meetings.providers import Busy, GoogleCalendar, MicrosoftCalendar
from apps.messaging import oauth
from apps.messaging.providers.base import MailboxAuthError

pytestmark = pytest.mark.django_db

START = "/api/v1/messaging/oauth"
CALLBACK = "/api/v1/messaging/oauth/callback"

CONFIGURED = {
    "CALENDAR_OAUTH_GOOGLE_CLIENT_ID": "cg-id",
    "CALENDAR_OAUTH_GOOGLE_CLIENT_SECRET": "cg-secret",
    "CALENDAR_OAUTH_MICROSOFT_CLIENT_ID": "cm-id",
    "CALENDAR_OAUTH_MICROSOFT_CLIENT_SECRET": "cm-secret",
}


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    cache.clear()


@pytest.fixture
def configured():
    with override_settings(**CONFIGURED):
        yield


@pytest.fixture
def client(auth_client: Callable[..., Any], owner: Any, organization: Any) -> Any:
    return auth_client(owner, organization)


@pytest.fixture
def fake_oauth(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {
        "calls": [],
        "token": {"access_token": "AT1", "refresh_token": "RT1", "expires_in": 3600},
        "email": "ada@harmattanfleet.example",
    }

    def post(url: str, data: dict[str, str]) -> dict[str, Any]:
        state["calls"].append((url, data))
        return dict(state["token"])

    monkeypatch.setattr(oauth, "_post_form", post)
    monkeypatch.setattr(oauth, "_get_json", lambda url, token: {"email": state["email"]})
    return state


def begin(client: Any, provider: str) -> str:
    response = client.post(START, {"provider": provider, "purpose": "calendar"}, format="json")
    assert response.status_code == 200, response.content
    return parse_qs(urlparse(response.json()["url"]).query)["state"][0]


def soon(hours: int) -> datetime:
    return datetime.now(UTC).replace(minute=0, second=0, microsecond=0) + timedelta(hours=hours)


# --- what is offered ---------------------------------------------------------


def test_google_and_microsoft_stay_blocked_until_configured() -> None:
    for provider in ("google", "microsoft"):
        capability = providers.describe(provider)
        assert not capability.available
        assert capability.blocked_by
        assert isinstance(providers.client_for(provider), providers.UnavailableProvider)


def test_they_become_available_when_configured(configured: None) -> None:
    for provider in ("google", "microsoft"):
        assert providers.describe(provider).available
    assert isinstance(providers.client_for("google"), GoogleCalendar)
    assert isinstance(providers.client_for("microsoft"), MicrosoftCalendar)


def test_the_status_endpoint_reports_calendar_availability(client: Any, configured: None) -> None:
    body = client.get(START, {"purpose": "calendar"}).json()

    assert body == {"google": True, "microsoft": True}


def test_a_calendar_cannot_be_created_through_the_plain_form(client: Any, configured: None) -> None:
    response = client.post("/api/v1/meetings/calendars", {"provider": "google"}, format="json")

    assert response.status_code == 400


# --- starting ----------------------------------------------------------------


def test_google_asks_for_busy_times_and_never_the_mail_scope(client: Any, configured: None) -> None:
    url = client.post(START, {"provider": "google", "purpose": "calendar"}, format="json").json()[
        "url"
    ]
    scope = parse_qs(urlparse(url).query)["scope"][0]

    assert "calendar.freebusy" in scope
    assert "mail.google.com" not in scope
    assert parse_qs(urlparse(url).query)["client_id"] == ["cg-id"]


def test_microsoft_asks_for_basic_calendar_read_only(client: Any, configured: None) -> None:
    url = client.post(
        START, {"provider": "microsoft", "purpose": "calendar"}, format="json"
    ).json()["url"]
    scope = parse_qs(urlparse(url).query)["scope"][0]

    assert "Calendars.ReadBasic" in scope
    assert "SMTP" not in scope


def test_a_mail_provider_name_is_not_a_calendar(client: Any, configured: None) -> None:
    response = client.post(START, {"provider": "gmail", "purpose": "calendar"}, format="json")

    assert response.status_code == 400


# --- the callback ------------------------------------------------------------


def test_a_good_callback_connects_only_after_a_first_read(
    client: Any,
    api_client: Any,
    organization: Any,
    owner: Any,
    configured: None,
    fake_oauth: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        GoogleCalendar,
        "busy",
        lambda self, *, connection, start, end: [Busy(soon(2), soon(3))],
    )

    response = api_client.get(CALLBACK, {"code": "abc", "state": begin(client, "google")})

    assert response.status_code == 302
    assert "/meetings" in response["Location"]
    assert "oauth=connected" in response["Location"]
    with tenant_context(organization=organization):
        connection = CalendarConnection.objects.get()
        assert connection.status == ConnectionStatus.CONNECTED
        assert connection.user == owner
        assert connection.get_secret() == "RT1"
        assert connection.calendar_name == "ada@harmattanfleet.example"
        assert BusyBlock.objects.filter(connection=connection).count() == 1


def test_a_calendar_that_cannot_be_read_is_not_connected(
    client: Any,
    api_client: Any,
    organization: Any,
    configured: None,
    fake_oauth: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(self: Any, *, connection: Any, start: Any, end: Any) -> list[Busy]:
        raise MailboxAuthError("The calendar provider refused access. Reconnect this calendar.")

    monkeypatch.setattr(MicrosoftCalendar, "busy", refuse)

    response = api_client.get(CALLBACK, {"code": "abc", "state": begin(client, "microsoft")})

    assert "oauth=error" in response["Location"]
    with tenant_context(organization=organization):
        connection = CalendarConnection.objects.get()
        assert connection.status == ConnectionStatus.ERROR
        assert "Reconnect" in connection.last_error


def test_signing_in_again_keeps_the_same_connection(
    client: Any,
    api_client: Any,
    organization: Any,
    configured: None,
    fake_oauth: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(GoogleCalendar, "busy", lambda self, **kw: [])
    api_client.get(CALLBACK, {"code": "a", "state": begin(client, "google")})
    fake_oauth["token"]["refresh_token"] = "RT2"

    api_client.get(CALLBACK, {"code": "b", "state": begin(client, "google")})

    with tenant_context(organization=organization):
        assert CalendarConnection.objects.count() == 1
        assert CalendarConnection.objects.get().get_secret() == "RT2"


# --- reading -----------------------------------------------------------------


@pytest.fixture
def google_connection(organization: Any, owner: Any, configured: None) -> CalendarConnection:
    with tenant_context(organization=organization):
        connection = CalendarConnection(
            organization=organization,
            user=owner,
            provider=CalendarProvider.GOOGLE,
            status=ConnectionStatus.CONNECTED,
            external_id="primary",
        )
        connection.set_secret("RT")
        connection.save()
        return connection


@pytest.fixture
def microsoft_connection(organization: Any, owner: Any, configured: None) -> CalendarConnection:
    with tenant_context(organization=organization):
        connection = CalendarConnection(
            organization=organization,
            user=owner,
            provider=CalendarProvider.MICROSOFT,
            status=ConnectionStatus.CONNECTED,
        )
        connection.set_secret("RT")
        connection.save()
        return connection


def test_google_busy_periods_are_parsed(
    google_connection: Any, fake_oauth: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: dict[str, Any] = {}

    def fake(method: str, url: str, token: str, **kwargs: Any) -> dict[str, Any]:
        sent.update(method=method, url=url, token=token, body=kwargs["json"])
        return {
            "calendars": {
                "primary": {
                    "busy": [{"start": "2026-12-07T09:00:00Z", "end": "2026-12-07T10:30:00Z"}]
                }
            }
        }

    monkeypatch.setattr(providers, "_json", fake)
    now = datetime(2026, 12, 7, tzinfo=UTC)

    blocks = GoogleCalendar().busy(
        connection=google_connection, start=now, end=now + timedelta(days=3)
    )

    assert blocks == [
        Busy(datetime(2026, 12, 7, 9, tzinfo=UTC), datetime(2026, 12, 7, 10, 30, tzinfo=UTC))
    ]
    assert sent["method"] == "POST"
    assert sent["token"] == "AT1"
    assert sent["body"]["items"] == [{"id": "primary"}]


def test_google_reporting_an_error_is_not_read_as_free(
    google_connection: Any, fake_oauth: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        providers,
        "_json",
        lambda *a, **k: {"calendars": {"primary": {"errors": [{"reason": "notFound"}]}}},
    )
    now = datetime(2026, 12, 7, tzinfo=UTC)

    with pytest.raises(NotImplementedError):
        GoogleCalendar().busy(connection=google_connection, start=now, end=now + timedelta(days=1))


def test_microsoft_skips_free_and_cancelled_and_reads_every_page(
    microsoft_connection: Any, fake_oauth: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages = [
        {
            "value": [
                {
                    "start": {"dateTime": "2026-12-07T09:00:00.0000000"},
                    "end": {"dateTime": "2026-12-07T10:00:00.0000000"},
                    "showAs": "busy",
                },
                {
                    "start": {"dateTime": "2026-12-07T11:00:00.0000000"},
                    "end": {"dateTime": "2026-12-07T12:00:00.0000000"},
                    "showAs": "free",
                },
                {
                    "start": {"dateTime": "2026-12-07T13:00:00.0000000"},
                    "end": {"dateTime": "2026-12-07T14:00:00.0000000"},
                    "showAs": "busy",
                    "isCancelled": True,
                },
            ],
            "@odata.nextLink": "https://graph.microsoft.com/next",
        },
        {
            "value": [
                {
                    "start": {"dateTime": "2026-12-08T09:00:00.0000000"},
                    "end": {"dateTime": "2026-12-08T09:30:00.0000000"},
                    "showAs": "tentative",
                },
            ]
        },
    ]
    monkeypatch.setattr(providers, "_json", lambda *a, **k: pages.pop(0))
    now = datetime(2026, 12, 7, tzinfo=UTC)

    blocks = MicrosoftCalendar().busy(
        connection=microsoft_connection, start=now, end=now + timedelta(days=3)
    )

    assert [b.starts_at.hour for b in blocks] == [9, 9]
    assert blocks[0].starts_at.tzinfo is not None


def test_microsoft_with_too_many_pages_refuses_rather_than_claim_free(
    microsoft_connection: Any, fake_oauth: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        providers, "_json", lambda *a, **k: {"value": [], "@odata.nextLink": "https://x/next"}
    )
    now = datetime(2026, 12, 7, tzinfo=UTC)

    with pytest.raises(NotImplementedError):
        MicrosoftCalendar().busy(
            connection=microsoft_connection, start=now, end=now + timedelta(days=3)
        )


def test_a_revoked_grant_marks_the_connection_as_not_working(
    google_connection: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(self: Any, *, connection: Any, start: Any, end: Any) -> list[Busy]:
        raise MailboxAuthError("The calendar provider refused access. Reconnect this calendar.")

    monkeypatch.setattr(GoogleCalendar, "busy", refuse)

    with pytest.raises(MailboxAuthError):
        providers.sync_busy(connection=google_connection)

    google_connection.refresh_from_db()
    assert google_connection.status == ConnectionStatus.ERROR
    assert not google_connection.is_fresh


def test_mail_and_calendar_tokens_never_share_a_cache_entry(
    google_connection: Any, fake_oauth: dict
) -> None:
    cache.set(f"mail-oauth-access:{google_connection.pk}", "MAIL-TOKEN", 600)

    assert oauth.access_token(google_connection, oauth.CALENDAR) == "AT1"
