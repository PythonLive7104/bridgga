"""Bookings arriving from Calendly and Cal.com (PRD sections 45, 108).

Same contract as the delivery and inbound webhooks in 3.7 and 3.8, and for
the same reason: a provider cannot hold a session, so the signature is what
authenticates the request and the token in the URL says which connection it
is for.

## A signature check that cannot be skipped by accident

``verify`` raises unless the payload is signed with the secret for that
connection. A connection with no webhook secret stored **fails closed** --
the alternative, accepting anything while the customer has not finished
setting it up, means an unauthenticated endpoint that writes rows into a
tenant's diary.

## Idempotency is the provider's event id, not ours

Calendly and Cal.com both retry. The unique index on
``(organization, source, external_id)`` turns a retry into a no-op, and
``book`` returns the existing meeting rather than raising. Without that, one
booking becomes three meetings and three sets of reminders.

## A cancellation from the provider is a cancellation here

Not a deletion. The row stays with its reason, because "they booked and then
cancelled an hour later" is a fact a salesperson wants, and a deleted row
says the meeting never existed.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime
from typing import Any

import structlog
from django.utils.dateparse import parse_datetime

from apps.meetings.models import CalendarProvider, MeetingSource, MeetingStatus

logger = structlog.get_logger(__name__)


class WebhookRejected(Exception):
    """The request was not accepted. The message is for a log, not a caller."""


def verify(*, connection: Any, body: bytes, signature: str) -> None:
    """Raise unless ``body`` was signed with this connection's secret.

    Compared with ``compare_digest``: a plain ``==`` on a signature leaks
    its length and prefix through timing, which is the textbook way to forge
    one a byte at a time.
    """
    secret = connection.get_webhook_secret()
    if not secret:
        # Fails closed. An endpoint that accepts anything while setup is
        # half-done is an unauthenticated write into somebody's diary.
        raise WebhookRejected("no webhook secret is configured for this connection")
    if not signature:
        raise WebhookRejected("no signature on the request")

    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    # Providers prefix differently -- "v1=..." in Calendly, bare hex in
    # Cal.com -- so the comparison is against the last field either way.
    offered = signature.split("=")[-1].strip()
    if not hmac.compare_digest(expected, offered):
        raise WebhookRejected("signature did not match")


# --------------------------------------------------------------------------- #
# Payload shapes
# --------------------------------------------------------------------------- #


def _when(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    parsed = parse_datetime(str(value))
    return parsed


def parse_calendly(payload: dict[str, Any]) -> dict[str, Any]:
    """One Calendly event into the fields this product stores.

    Only what is needed: who, when, and the provider's id. A webhook body
    carries far more, and storing a stranger's answers to somebody else's
    custom questions is not something this product has a reason to do.
    """
    event = str(payload.get("event") or "")
    body = payload.get("payload") or {}
    invitee = body.get("invitee") or body
    scheduled = body.get("scheduled_event") or body

    return {
        "kind": "cancelled" if "canceled" in event or "cancelled" in event else "booked",
        "external_id": str(body.get("uri") or invitee.get("uri") or "").split("/")[-1],
        "email": str(invitee.get("email") or "").strip().lower(),
        "name": str(invitee.get("name") or "").strip(),
        "starts_at": _when(scheduled.get("start_time")),
        "ends_at": _when(scheduled.get("end_time")),
        "timezone": str(invitee.get("timezone") or "UTC"),
        "note": str(body.get("text_reminder_number") or "") and "",
        "reason": str(body.get("cancellation", {}).get("reason") or ""),
    }


def parse_calcom(payload: dict[str, Any]) -> dict[str, Any]:
    """One Cal.com event into the same shape."""
    trigger = str(payload.get("triggerEvent") or "").upper()
    body = payload.get("payload") or {}
    attendees = body.get("attendees") or [{}]
    attendee = attendees[0] if attendees else {}

    return {
        "kind": "cancelled" if "CANCEL" in trigger else "booked",
        "external_id": str(body.get("uid") or body.get("bookingId") or ""),
        "email": str(attendee.get("email") or "").strip().lower(),
        "name": str(attendee.get("name") or "").strip(),
        "starts_at": _when(body.get("startTime")),
        "ends_at": _when(body.get("endTime")),
        "timezone": str(attendee.get("timeZone") or "UTC"),
        "note": str(body.get("additionalNotes") or ""),
        "reason": str(body.get("cancellationReason") or ""),
    }


PARSERS = {
    CalendarProvider.CALENDLY: parse_calendly,
    CalendarProvider.CALCOM: parse_calcom,
}

SOURCES = {
    CalendarProvider.CALENDLY: MeetingSource.CALENDLY,
    CalendarProvider.CALCOM: MeetingSource.CALCOM,
}


def handle(*, connection: Any, body: bytes, signature: str) -> dict[str, Any]:
    """Verify, parse and apply one webhook. Returns what it did.

    Never raises for a payload it does not recognise: a provider adding an
    event type must not turn into a wall of 500s and a disabled webhook on
    their side. It raises for a bad signature, which is the one case where
    silence would be wrong.
    """
    verify(connection=connection, body=body, signature=signature)

    parser = PARSERS.get(connection.provider)
    if parser is None:
        return {"ignored": f"{connection.provider} does not send bookings here"}

    try:
        payload = json.loads(body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError) as exc:
        raise WebhookRejected(f"body was not JSON: {exc}") from exc

    parsed = parser(payload)
    if not parsed["email"] or parsed["starts_at"] is None:
        return {"ignored": "the payload named no guest or no time"}

    if parsed["kind"] == "cancelled":
        return _cancel(connection=connection, parsed=parsed)
    return _book(connection=connection, parsed=parsed)


def _link_for(connection: Any) -> Any:
    """Which booking link an external booking belongs to.

    The one attached to this connection, where there is one. A meeting with
    no link still records fine -- it simply gets no reminders, because the
    reminder offsets live on the link.
    """
    return connection.booking_links.filter(is_active=True).order_by("pk").first()


def _book(*, connection: Any, parsed: dict[str, Any]) -> dict[str, Any]:
    from apps.common.tenancy import tenant_context
    from apps.meetings.models import Meeting
    from apps.meetings.services import book, schedule_reminders

    organization = connection.organization
    source = SOURCES[connection.provider]
    link = _link_for(connection)

    if link is not None:
        # Through the normal path, so the conflict check, the person match
        # and the reminders all behave identically to a native booking.
        result = book(
            link=link,
            starts_at=parsed["starts_at"],
            guest_email=parsed["email"],
            guest_name=parsed["name"],
            guest_note=parsed["note"],
            timezone_name=parsed["timezone"],
            source=source,
            external_id=parsed["external_id"],
        )
        if result.ok:
            return {"booked": str(result.meeting.public_id), "reminders": result.reminders}
        # A provider's booking is a fact that already happened on their
        # side. Refusing it here would leave the two systems disagreeing
        # about a meeting the guest has a confirmation for, so it is
        # recorded anyway -- with the conflict named.
        logger.info(
            "external_booking_conflicts",
            provider=connection.provider,
            reason=result.reason[:120],
        )

    with tenant_context(organization=organization):
        meeting, created = Meeting.objects.update_or_create(
            organization=organization,
            source=source,
            external_id=parsed["external_id"],
            defaults={
                "booking_link": link,
                "organizer": connection.user,
                "guest_email": parsed["email"],
                "guest_name": parsed["name"],
                "guest_note": parsed["note"],
                "starts_at": parsed["starts_at"],
                "ends_at": parsed["ends_at"] or parsed["starts_at"],
                "timezone_name": parsed["timezone"],
                "status": MeetingStatus.SCHEDULED,
                # Their calendar, their check. We did not do one.
                "calendar_was_checked": False,
            },
        )
        if created and link is not None:
            schedule_reminders(meeting=meeting)
    return {"booked": str(meeting.public_id), "created": created}


def _cancel(*, connection: Any, parsed: dict[str, Any]) -> dict[str, Any]:
    from apps.meetings.models import Meeting
    from apps.meetings.services import cancel

    meeting = Meeting.all_objects.filter(
        organization=connection.organization,
        source=SOURCES[connection.provider],
        external_id=parsed["external_id"],
    ).first()
    if meeting is None:
        return {"ignored": "no meeting here matches that booking"}

    cancel(meeting=meeting, reason=parsed["reason"] or "Cancelled in the provider.")
    return {"cancelled": str(meeting.public_id)}


__all__ = [
    "PARSERS",
    "SOURCES",
    "WebhookRejected",
    "handle",
    "parse_calcom",
    "parse_calendly",
    "verify",
]
