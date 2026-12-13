"""Which language the API answers in.

The web app keeps the reader's choice in a ``bridgga_locale`` cookie and, when
they are signed in, in ``User.locale``. The two reach the API differently: the
cookie comes with every request through the web proxy, so it is what the person
is looking at *right now* (even if saving the choice to their account failed),
and the account setting is the fallback for clients that do not send it.

Resolution order, first match wins: the cookie, the signed-in user's saved
language, the browser's ``Accept-Language``, then English.

Only text written by the server is affected. Stored content (an AI-written
email, a saved advisor report) keeps the language it was written in.
"""

from __future__ import annotations

from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.utils import translation

LOCALE_COOKIE = "bridgga_locale"


def _supported(code: str | None) -> str | None:
    if not code:
        return None
    code = code.lower().replace("_", "-")
    available = {lang for lang, _name in settings.LANGUAGES}
    if code in available:
        return code
    base = code.split("-")[0]
    return base if base in available else None


def resolve_language(request: HttpRequest) -> str:
    chosen = _supported(request.COOKIES.get(LOCALE_COOKIE))
    if chosen:
        return chosen

    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        chosen = _supported(getattr(user, "locale", ""))
        if chosen:
            return chosen

    header = request.META.get("HTTP_ACCEPT_LANGUAGE", "")
    for part in header.split(","):
        chosen = _supported(part.split(";")[0].strip())
        if chosen:
            return chosen
    return settings.LANGUAGE_CODE


class UserLocaleMiddleware:
    """Activate the resolved language for the request, and say which it was."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        language = resolve_language(request)
        translation.activate(language)
        request.LANGUAGE_CODE = language  # type: ignore[attr-defined]
        try:
            response = self.get_response(request)
        finally:
            translation.deactivate()
        response.headers.setdefault("Content-Language", language)
        return response
