"""Connecting Gmail and Microsoft 365 by OAuth (PRD section 39).

Every call to Google and Microsoft is replaced: nothing here has touched a real
provider. What is tested is our side of the contract: the state that guards
the callback, what is stored and what is not, that a refresh is cached and a
rotated token kept, and that the existing SMTP and IMAP code logs in with
XOAUTH2 instead of a password.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from django.core.cache import cache
from django.test import override_settings

from apps.common.tenancy import tenant_context
from apps.messaging import oauth, sync
from apps.messaging.models import MailboxConnection, MailboxProvider, MailboxStatus
from apps.messaging.providers import OAuthPending, SmtpProvider, provider_for
from apps.messaging.providers.base import MailboxAuthError
from apps.organizations.roles import Role

pytestmark = pytest.mark.django_db

START = "/api/v1/messaging/oauth"
CALLBACK = "/api/v1/messaging/oauth/callback"

CONFIGURED = {
    "MAIL_OAUTH_GOOGLE_CLIENT_ID": "g-id",
    "MAIL_OAUTH_GOOGLE_CLIENT_SECRET": "g-secret",
    "MAIL_OAUTH_MICROSOFT_CLIENT_ID": "m-id",
    "MAIL_OAUTH_MICROSOFT_CLIENT_SECRET": "m-secret",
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
def fake_provider(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Replace the two HTTP calls. ``calls`` records what we sent."""
    state: dict[str, Any] = {
        "calls": [],
        "token": {"access_token": "AT1", "refresh_token": "RT1", "expires_in": 3600},
        "email": "ada@harmattanfleet.example",
    }

    def post(url: str, data: dict[str, str]) -> dict[str, Any]:
        state["calls"].append((url, data))
        return dict(state["token"])

    def get(url: str, token: str) -> dict[str, Any]:
        return {"email": state["email"]}

    monkeypatch.setattr(oauth, "_post_form", post)
    monkeypatch.setattr(oauth, "_get_json", get)
    monkeypatch.setattr(SmtpProvider, "verify", lambda self, mailbox: None)
    return state


def begin(client: Any, provider: str = "gmail") -> str:
    response = client.post(START, {"provider": provider}, format="json")
    assert response.status_code == 200, response.content
    return parse_qs(urlparse(response.json()["url"]).query)["state"][0]


# --- starting ---------------------------------------------------------------


def test_nothing_is_offered_until_the_app_is_configured(client: Any) -> None:
    assert client.get(START).json() == {"gmail": False, "microsoft": False}
    assert client.post(START, {"provider": "gmail"}, format="json").status_code == 400


def test_the_sign_in_url_carries_what_the_provider_needs(client: Any, configured: None) -> None:
    url = client.post(START, {"provider": "gmail"}, format="json").json()["url"]
    query = parse_qs(urlparse(url).query)

    assert url.startswith("https://accounts.google.com/")
    assert query["client_id"] == ["g-id"]
    assert query["access_type"] == ["offline"], "or Google returns no refresh token"
    assert "https://mail.google.com/" in query["scope"][0]
    assert query["redirect_uri"][0].endswith("/api/v1/messaging/oauth/callback")


def test_microsoft_asks_for_smtp_imap_and_offline_access(client: Any, configured: None) -> None:
    url = client.post(START, {"provider": "microsoft"}, format="json").json()["url"]
    scope = parse_qs(urlparse(url).query)["scope"][0]

    assert "offline_access" in scope
    assert "SMTP.Send" in scope
    assert "IMAP.AccessAsUser.All" in scope


def test_only_a_manager_can_start(
    auth_client: Callable[..., Any],
    make_member: Callable[..., Any],
    organization: Any,
    configured: None,
) -> None:
    viewer = make_member(organization, Role.VIEWER).user

    response = auth_client(viewer, organization).post(START, {"provider": "gmail"}, format="json")

    assert response.status_code == 403


# --- the callback -----------------------------------------------------------


def test_a_good_callback_connects_the_mailbox(
    client: Any, api_client: Any, organization: Any, configured: None, fake_provider: dict
) -> None:
    state = begin(client)

    response = api_client.get(CALLBACK, {"code": "abc", "state": state})

    assert response.status_code == 302
    assert "oauth=connected" in response["Location"]
    with tenant_context(organization=organization):
        mailbox = MailboxConnection.objects.get(email_address="ada@harmattanfleet.example")
    assert mailbox.provider == MailboxProvider.GMAIL
    assert mailbox.status == MailboxStatus.CONNECTED
    assert mailbox.get_secret() == "RT1"
    assert "RT1" not in mailbox.secret_encrypted, "stored encrypted"
    assert mailbox.warmup_started_on is not None, "a new mailbox ramps up"


def test_the_code_is_exchanged_with_our_client(
    client: Any, api_client: Any, configured: None, fake_provider: dict
) -> None:
    api_client.get(CALLBACK, {"code": "abc", "state": begin(client)})

    url, data = fake_provider["calls"][0]
    assert url == "https://oauth2.googleapis.com/token"
    assert data["code"] == "abc"
    assert data["client_secret"] == "g-secret"


def test_signing_in_again_repairs_the_same_mailbox(
    client: Any, api_client: Any, organization: Any, configured: None, fake_provider: dict
) -> None:
    api_client.get(CALLBACK, {"code": "a", "state": begin(client)})
    with tenant_context(organization=organization):
        MailboxConnection.objects.update(daily_limit=77)
    fake_provider["token"]["refresh_token"] = "RT2"

    api_client.get(CALLBACK, {"code": "b", "state": begin(client)})

    with tenant_context(organization=organization):
        assert MailboxConnection.objects.count() == 1
        mailbox = MailboxConnection.objects.get()
    assert mailbox.get_secret() == "RT2"
    assert mailbox.daily_limit == 77, "limits survive a reconnect"


def test_a_state_cannot_be_used_twice(
    client: Any, api_client: Any, configured: None, fake_provider: dict
) -> None:
    state = begin(client)
    api_client.get(CALLBACK, {"code": "a", "state": state})

    second = api_client.get(CALLBACK, {"code": "a", "state": state})

    assert "oauth=error" in second["Location"]


def test_a_forged_state_is_refused(api_client: Any, configured: None, fake_provider: dict) -> None:
    response = api_client.get(CALLBACK, {"code": "a", "state": "not-signed"})

    assert "oauth=error" in response["Location"]
    assert fake_provider["calls"] == [], "no code was exchanged"


def test_a_user_who_declined_is_sent_back_with_an_error(api_client: Any) -> None:
    response = api_client.get(CALLBACK, {"error": "access_denied"})

    assert "oauth=error" in response["Location"]


def test_no_refresh_token_is_an_error_not_a_half_connection(
    client: Any, api_client: Any, organization: Any, configured: None, fake_provider: dict
) -> None:
    fake_provider["token"] = {"access_token": "AT", "expires_in": 3600}

    response = api_client.get(CALLBACK, {"code": "a", "state": begin(client)})

    assert "oauth=error" in response["Location"]
    with tenant_context(organization=organization):
        assert MailboxConnection.objects.count() == 0


def test_a_mailbox_that_fails_verification_is_reported(
    client: Any, api_client: Any, configured: None, fake_provider: dict, monkeypatch
) -> None:
    def refuse(self: Any, mailbox: Any) -> None:
        raise MailboxAuthError("SMTP AUTH is disabled for this tenant.")

    monkeypatch.setattr(SmtpProvider, "verify", refuse)

    response = api_client.get(CALLBACK, {"code": "a", "state": begin(client)})

    assert "oauth=error" in response["Location"]
    assert "disabled" in response["Location"]


# --- tokens -----------------------------------------------------------------


@pytest.fixture
def oauth_mailbox(organization: Any, configured: None) -> MailboxConnection:
    with tenant_context(organization=organization):
        box = MailboxConnection(
            organization=organization,
            provider=MailboxProvider.MICROSOFT,
            email_address="ada@harmattanfleet.example",
            status=MailboxStatus.CONNECTED,
        )
        box.set_secret("RT-old")
        box.save()
        return box


def test_an_access_token_is_refreshed_once_then_cached(
    oauth_mailbox: Any, fake_provider: dict
) -> None:
    assert oauth.access_token(oauth_mailbox) == "AT1"
    assert oauth.access_token(oauth_mailbox) == "AT1"

    assert len(fake_provider["calls"]) == 1


def test_a_rotated_refresh_token_is_kept(oauth_mailbox: Any, fake_provider: dict) -> None:
    fake_provider["token"]["refresh_token"] = "RT-new"

    oauth.access_token(oauth_mailbox)

    oauth_mailbox.refresh_from_db()
    assert oauth_mailbox.get_secret() == "RT-new"


def test_the_access_token_is_never_stored_in_the_database(
    oauth_mailbox: Any, fake_provider: dict
) -> None:
    oauth.access_token(oauth_mailbox)

    oauth_mailbox.refresh_from_db()
    assert "AT1" not in oauth_mailbox.secret_encrypted
    assert oauth_mailbox.get_secret() != "AT1"


def test_xoauth2_has_the_documented_shape() -> None:
    assert (
        oauth.xoauth2_string("a@b.example", "TOK") == "user=a@b.example\x01auth=Bearer TOK\x01\x01"
    )
    decoded = base64.b64decode(oauth.xoauth2_b64("a@b.example", "TOK")).decode()
    assert decoded.endswith("\x01\x01")


# --- the protocols ----------------------------------------------------------


class FakeSmtp:
    def __init__(self, codes: list[int]) -> None:
        self.codes = codes
        self.sent: list[str] = []
        self.closed = False

    def docmd(self, cmd: str, arg: str = "") -> tuple[int, bytes]:
        self.sent.append(f"{cmd} {arg}".strip())
        return self.codes.pop(0), b""

    def close(self) -> None:
        self.closed = True


def test_smtp_logs_in_with_xoauth2(oauth_mailbox: Any, fake_provider: dict) -> None:
    connection = FakeSmtp([235])

    SmtpProvider._login_oauth(connection, oauth_mailbox)  # type: ignore[arg-type]

    assert connection.sent[0].startswith("AUTH XOAUTH2 ")


def test_a_rejected_token_is_retried_once_with_a_fresh_one(
    oauth_mailbox: Any, fake_provider: dict
) -> None:
    connection = FakeSmtp([535, 235])

    SmtpProvider._login_oauth(connection, oauth_mailbox)  # type: ignore[arg-type]

    assert len(fake_provider["calls"]) == 2, "the cached token was dropped and refreshed"


def test_a_token_rejected_twice_is_an_auth_error(oauth_mailbox: Any, fake_provider: dict) -> None:
    connection = FakeSmtp([535, 535])

    with pytest.raises(MailboxAuthError):
        SmtpProvider._login_oauth(connection, oauth_mailbox)  # type: ignore[arg-type]
    assert connection.closed


def test_imap_authenticates_with_xoauth2(
    oauth_mailbox: Any, fake_provider: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    class FakeImap:
        def __init__(self, host: str, port: int, timeout: int = 0) -> None:
            seen["host"] = host

        def authenticate(self, mechanism: str, callback: Callable[[Any], bytes]) -> None:
            seen["mechanism"] = mechanism
            seen["blob"] = callback(None)

        def login(self, *a: Any) -> None:
            raise AssertionError("must not use a password")

        def select(self, *a: Any, **k: Any) -> None: ...

        def search(self, *a: Any) -> tuple[str, list[bytes]]:
            return "OK", [b""]

        def logout(self) -> None: ...

    monkeypatch.setattr(sync.imaplib, "IMAP4_SSL", FakeImap)

    assert sync.fetch(mailbox=oauth_mailbox) == []
    assert seen["mechanism"] == "XOAUTH2"
    assert seen["host"] == "outlook.office365.com"
    assert seen["blob"].startswith(b"user=ada@harmattanfleet.example")


# --- when it is not configured ---------------------------------------------


def test_unconfigured_deployments_behave_as_before(organization: Any) -> None:
    with tenant_context(organization=organization):
        box = MailboxConnection(
            organization=organization,
            provider=MailboxProvider.GMAIL,
            email_address="x@harmattanfleet.example",
            status=MailboxStatus.CONNECTED,
        )
        box.save()

    assert isinstance(provider_for(box), OAuthPending)
    with pytest.raises(sync.NotConfigured):
        sync.fetch(mailbox=box)


def test_configured_deployments_send_through_smtp(oauth_mailbox: Any) -> None:
    assert isinstance(provider_for(oauth_mailbox), SmtpProvider)
