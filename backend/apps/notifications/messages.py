"""What a notification says, kept as a code and some values.

A row used to store the finished English sentence, so a French reader got
English for ever. Now the row stores ``code`` and ``params`` and the sentence is
built when it is read, in the reader's language. ``title`` and ``body`` are still
stored, in English, for a row written before this existed and as a fallback.

Values that are data (a campaign name, an email address, the text of a reply)
are passed through untouched. Only the fixed wording is translated.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from django.utils import translation
from django.utils.formats import date_format
from django.utils.translation import gettext as _


def _when(value: Any, fmt: str) -> str:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return date_format(value, fmt) if isinstance(value, (date, datetime)) else ""


def _billing_review(p: dict) -> tuple[str, str]:
    return (
        _("A payment needs review"),
        _("A payment arrived that does not match the request. Nothing was changed."),
    )


def _billing_failed(p: dict) -> tuple[str, str]:
    reason = _(p.get("reason") or "The card was declined.")
    grace = p.get("grace")
    body = reason
    if grace:
        body += " " + _("Update your payment method before %(date)s.") % {
            "date": _when(grace, "d F")
        }
    return _("Your payment failed"), body


def _billing_free(p: dict) -> tuple[str, str]:
    return (
        _("Your workspace is on the Free plan"),
        _(p.get("why", "")) + " " + _("Your data is untouched; plan limits now apply."),
    )


def _billing_renewal(p: dict) -> tuple[str, str]:
    return (
        _("Your renewal needs a payment"),
        _("No card is saved, so we emailed a payment link. Pay before %(date)s to keep your plan.")
        % {"date": _when(p.get("date"), "d F")},
    )


def _campaign_paused(p: dict) -> tuple[str, str]:
    return (
        _("Campaign paused: %(name)s") % {"name": p.get("name", "")},
        p.get("reason") or _("Paused by a person."),
    )


def _meeting_booked(p: dict) -> tuple[str, str]:
    return (
        _("Meeting booked with %(who)s") % {"who": p.get("who", "")},
        _("%(when)s UTC") % {"when": _when(p.get("starts_at"), "l d F, H:i")},
    )


def _reply(key: str):
    def build(p: dict) -> tuple[str, str]:
        who = p.get("who") or _("A prospect")
        title = (_("%(who)s is interested") if key == "interested" else _("%(who)s replied")) % {
            "who": who
        }
        return title, p.get("body", "")

    return build


def _mailbox_error(p: dict) -> tuple[str, str]:
    return (
        _("Mailbox %(email)s could not connect") % {"email": p.get("email", "")},
        p.get("body", ""),
    )


def _deal_won(p: dict) -> tuple[str, str]:
    return _("Deal won: %(title)s") % {"title": p.get("title", "")}, ""


REGISTRY = {
    "billing.review": _billing_review,
    "billing.failed": _billing_failed,
    "billing.free": _billing_free,
    "billing.renewal_link": _billing_renewal,
    "campaign.paused": _campaign_paused,
    "meeting.booked": _meeting_booked,
    "reply.interested": _reply("interested"),
    "reply.replied": _reply("replied"),
    "mailbox.error": _mailbox_error,
    "deal.won": _deal_won,
}


def render(
    code: str, params: dict | None, *, language: str | None = None
) -> tuple[str, str] | None:
    """(title, body) in ``language`` (default: the active one), or None if unknown."""
    build = REGISTRY.get(code)
    if build is None:
        return None
    if language is None:
        return build(params or {})
    with translation.override(language):
        return build(params or {})


def for_row(row: Any, *, language: str | None = None) -> tuple[str, str]:
    """What to show for a stored row: built from its code, else as stored."""
    built = render(row.code, row.params, language=language) if row.code else None
    return built if built else (row.title, row.body)
