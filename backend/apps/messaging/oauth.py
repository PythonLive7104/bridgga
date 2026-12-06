"""Connecting Gmail and Microsoft 365 mailboxes (PRD section 39).

**One credential, two protocols.** Both providers accept an OAuth access token
as the password for SMTP and IMAP (the XOAUTH2 mechanism). So connecting
through OAuth does not need a second send path or a second reply reader: it
needs a way to get and refresh a token, and the existing SMTP and IMAP code
logs in with it. That keeps every limit, header and threading rule in one
place.

**What is stored is the refresh token**, encrypted in ``secret_encrypted``
like any other credential. Access tokens live an hour and are kept only in the
cache, never in the database.

**This is a separate OAuth app from the sign-in one.** Mail scopes are
"restricted" at Google and need a security review. Sharing a client with login
would hold sign-in hostage to that review.

**Calendars use the same machinery** with ``purpose="calendar"``: a separate
OAuth app (``CALENDAR_OAUTH_*``) and read-only scopes that expose busy times and
nothing else, so a restricted mail scope is never attached to a calendar grant.

Not yet run against Google or Microsoft: it is built from their documentation
and tested with the HTTP calls replaced. See ``docs/deploy.md``.
"""

from __future__ import annotations

import base64
import secrets
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
import structlog
from django.conf import settings
from django.core import signing
from django.core.cache import cache

from apps.messaging.models import MailboxProvider
from apps.messaging.providers.base import MailboxAuthError, MailboxUnavailable, NotConfigured

logger = structlog.get_logger(__name__)

STATE_SALT = "messaging.oauth.state"
STATE_MAX_AGE = 600
HTTP_TIMEOUT = 15.0


@dataclass(frozen=True)
class OAuthApp:
    provider: str
    authorize_url: str
    token_url: str
    userinfo_url: str
    scopes: tuple[str, ...]
    client_id: str
    client_secret: str
    smtp: tuple[str, int]
    imap: tuple[str, int]
    extra_authorize: tuple[tuple[str, str], ...] = ()

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)


def redirect_uri() -> str:
    return f"{settings.PUBLIC_API_URL.rstrip('/')}/api/v1/messaging/oauth/callback"


MAIL = "mail"
CALENDAR = "calendar"
PURPOSES = (MAIL, CALENDAR)


def app_for(provider: str, purpose: str = MAIL) -> OAuthApp:
    if purpose == CALENDAR:
        return _calendar_app(provider)
    if provider == MailboxProvider.GMAIL:
        return OAuthApp(
            provider=provider,
            authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
            token_url="https://oauth2.googleapis.com/token",  # noqa: S106
            userinfo_url="https://openidconnect.googleapis.com/v1/userinfo",
            # The only scope that covers both SMTP and IMAP over XOAUTH2.
            scopes=("openid", "email", "https://mail.google.com/"),
            client_id=settings.MAIL_OAUTH_GOOGLE_CLIENT_ID,
            client_secret=settings.MAIL_OAUTH_GOOGLE_CLIENT_SECRET,
            smtp=("smtp.gmail.com", 587),
            imap=("imap.gmail.com", 993),
            # Without these Google returns no refresh token on a repeat consent.
            extra_authorize=(("access_type", "offline"), ("prompt", "consent")),
        )
    if provider == MailboxProvider.MICROSOFT:
        tenant = settings.MAIL_OAUTH_MICROSOFT_TENANT or "common"
        base = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0"
        return OAuthApp(
            provider=provider,
            authorize_url=f"{base}/authorize",
            token_url=f"{base}/token",
            userinfo_url="https://graph.microsoft.com/oidc/userinfo",
            scopes=(
                "openid",
                "email",
                "offline_access",
                "https://outlook.office.com/SMTP.Send",
                "https://outlook.office.com/IMAP.AccessAsUser.All",
            ),
            client_id=settings.MAIL_OAUTH_MICROSOFT_CLIENT_ID,
            client_secret=settings.MAIL_OAUTH_MICROSOFT_CLIENT_SECRET,
            smtp=("smtp.office365.com", 587),
            imap=("outlook.office365.com", 993),
            extra_authorize=(("prompt", "select_account"),),
        )
    raise NotConfigured(f"{provider!r} does not use OAuth.")


def _calendar_app(provider: str) -> OAuthApp:
    """Busy times only. ``freebusy`` and ``ReadBasic`` return no titles, bodies or guests."""
    if provider in ("google", MailboxProvider.GMAIL):
        return OAuthApp(
            provider="google",
            authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
            token_url="https://oauth2.googleapis.com/token",  # noqa: S106
            userinfo_url="https://openidconnect.googleapis.com/v1/userinfo",
            scopes=("openid", "email", "https://www.googleapis.com/auth/calendar.freebusy"),
            client_id=settings.CALENDAR_OAUTH_GOOGLE_CLIENT_ID,
            client_secret=settings.CALENDAR_OAUTH_GOOGLE_CLIENT_SECRET,
            smtp=("", 0),
            imap=("", 0),
            extra_authorize=(("access_type", "offline"), ("prompt", "consent")),
        )
    if provider == "microsoft":
        tenant = settings.CALENDAR_OAUTH_MICROSOFT_TENANT or "common"
        base = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0"
        return OAuthApp(
            provider="microsoft",
            authorize_url=f"{base}/authorize",
            token_url=f"{base}/token",
            userinfo_url="https://graph.microsoft.com/oidc/userinfo",
            scopes=(
                "openid",
                "email",
                "offline_access",
                "https://graph.microsoft.com/Calendars.ReadBasic",
            ),
            client_id=settings.CALENDAR_OAUTH_MICROSOFT_CLIENT_ID,
            client_secret=settings.CALENDAR_OAUTH_MICROSOFT_CLIENT_SECRET,
            smtp=("", 0),
            imap=("", 0),
            extra_authorize=(("prompt", "select_account"),),
        )
    raise NotConfigured(f"{provider!r} is not a calendar that uses OAuth.")


def availability(purpose: str = MAIL) -> dict[str, bool]:
    if purpose == CALENDAR:
        return {
            "google": app_for("google", CALENDAR).configured,
            "microsoft": app_for("microsoft", CALENDAR).configured,
        }
    return {
        MailboxProvider.GMAIL: app_for(MailboxProvider.GMAIL).configured,
        MailboxProvider.MICROSOFT: app_for(MailboxProvider.MICROSOFT).configured,
    }


def _require(provider: str, purpose: str = MAIL) -> OAuthApp:
    app = app_for(provider, purpose)
    if not app.configured:
        if purpose == CALENDAR:
            raise NotConfigured(
                f"{provider.title()} Calendar sign-in is not configured on this deployment."
            )
        raise NotConfigured(
            f"{MailboxProvider(provider).label} sign-in is not configured on this deployment. "
            "You can connect the same mailbox over SMTP with an app password."
        )
    return app


# --- the start of the flow ----------------------------------------------------


def start(*, provider: str, organization_id: str, user_id: str, purpose: str = MAIL) -> str:
    """The URL to send the customer's browser to."""
    app = _require(provider, purpose)
    nonce = secrets.token_urlsafe(16)
    cache.set(f"mail-oauth-nonce:{nonce}", 1, STATE_MAX_AGE)
    state = signing.dumps(
        {"p": provider, "o": organization_id, "u": user_id, "n": nonce, "k": purpose},
        salt=STATE_SALT,
    )
    params = {
        "client_id": app.client_id,
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "scope": " ".join(app.scopes),
        "state": state,
        **dict(app.extra_authorize),
    }
    return f"{app.authorize_url}?{urlencode(params)}"


@dataclass(frozen=True)
class State:
    provider: str
    organization_id: str
    user_id: str
    purpose: str = MAIL


def read_state(token: str) -> State:
    """Validate a returning state. Single use, and short lived."""
    try:
        data = signing.loads(token, salt=STATE_SALT, max_age=STATE_MAX_AGE)
    except signing.BadSignature as exc:
        raise MailboxAuthError("This sign-in link expired or was altered. Start again.") from exc
    key = f"mail-oauth-nonce:{data.get('n', '')}"
    if not cache.get(key):
        raise MailboxAuthError("This sign-in link was already used. Start again.")
    cache.delete(key)
    return State(
        provider=data["p"],
        organization_id=data["o"],
        user_id=data["u"],
        purpose=data.get("k", MAIL),
    )


# --- talking to the provider --------------------------------------------------


def _post_form(url: str, data: dict[str, str]) -> dict[str, Any]:
    try:
        response = httpx.post(url, data=data, timeout=HTTP_TIMEOUT)
    except httpx.HTTPError as exc:
        raise MailboxUnavailable(f"Could not reach the sign-in provider: {exc}") from exc
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code >= 500:
        raise MailboxUnavailable(f"The sign-in provider failed ({response.status_code}).")
    if response.status_code >= 400:
        # invalid_grant is a revoked or expired grant: retrying will not help.
        raise MailboxAuthError(
            f"The provider refused the sign-in: {str(body.get('error', 'unknown'))[:60]}."
        )
    return body


def _get_json(url: str, token: str) -> dict[str, Any]:
    try:
        response = httpx.get(
            url, headers={"Authorization": f"Bearer {token}"}, timeout=HTTP_TIMEOUT
        )
    except httpx.HTTPError as exc:
        raise MailboxUnavailable(f"Could not reach the sign-in provider: {exc}") from exc
    if response.status_code >= 400:
        raise MailboxAuthError("The provider would not say whose mailbox this is.")
    return response.json()


@dataclass(frozen=True)
class Grant:
    email: str
    refresh_token: str
    access_token: str
    expires_in: int


def exchange_code(*, provider: str, code: str, purpose: str = MAIL) -> Grant:
    app = _require(provider, purpose)
    body = _post_form(
        app.token_url,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri(),
            "client_id": app.client_id,
            "client_secret": app.client_secret,
        },
    )
    refresh = body.get("refresh_token", "")
    access = body.get("access_token", "")
    if not refresh or not access:
        raise MailboxAuthError(
            "The provider did not grant lasting access. Remove this app from the account's "
            "connected apps and try again."
        )
    info = _get_json(app.userinfo_url, access)
    email = str(info.get("email") or "").strip().lower()
    if not email:
        raise MailboxAuthError("The provider did not return an email address for this account.")
    return Grant(email, refresh, access, int(body.get("expires_in") or 3600))


def access_token(mailbox: Any, purpose: str = MAIL) -> str:
    """A current access token, refreshed when the cached one is gone.

    ``mailbox`` is anything with ``pk``, ``provider``, ``get_secret`` and
    ``set_secret``: a mailbox, or a calendar connection with ``purpose="calendar"``.
    """
    key = f"{purpose}-oauth-access:{mailbox.pk}"
    cached = cache.get(key)
    if cached:
        return cached
    app = _require(mailbox.provider, purpose)
    refresh = mailbox.get_secret()
    if not refresh:
        raise MailboxAuthError("This mailbox has no stored sign-in. Reconnect it.")
    body = _post_form(
        app.token_url,
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh,
            "client_id": app.client_id,
            "client_secret": app.client_secret,
        },
    )
    token = body.get("access_token", "")
    if not token:
        raise MailboxAuthError("The provider returned no access token. Reconnect this mailbox.")
    # A refresh may rotate the refresh token (Microsoft does). Keep the new one.
    if body.get("refresh_token") and body["refresh_token"] != refresh:
        mailbox.set_secret(body["refresh_token"])
        mailbox.save(update_fields=["secret_encrypted", "updated_at"])
    ttl = max(60, int(body.get("expires_in") or 3600) - 120)
    cache.set(key, token, ttl)
    return token


def forget_token(mailbox: Any, purpose: str = MAIL) -> None:
    cache.delete(f"{purpose}-oauth-access:{mailbox.pk}")


def xoauth2_string(user: str, token: str) -> str:
    """The SASL XOAUTH2 initial response, as the RFC-less-but-universal format."""
    return f"user={user}\x01auth=Bearer {token}\x01\x01"


def xoauth2_b64(user: str, token: str) -> str:
    return base64.b64encode(xoauth2_string(user, token).encode()).decode()


__all__ = [
    "CALENDAR",
    "MAIL",
    "Grant",
    "State",
    "access_token",
    "app_for",
    "availability",
    "exchange_code",
    "forget_token",
    "read_state",
    "redirect_uri",
    "start",
    "xoauth2_b64",
    "xoauth2_string",
]
