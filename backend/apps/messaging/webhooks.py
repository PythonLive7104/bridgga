"""Receiving provider events (PRD sections 39 and 108).

**This endpoint can suppress an arbitrary email address.** A forged complaint
event removes a real prospect from a customer's reachable audience, silently
and permanently -- ``COMPLAINED`` is in ``PERMANENT_REASONS``. That makes
signature verification the whole of this module's security, not a hardening
detail, and §108 names webhook spoofing as a test that must exist.

Four rules follow, and none of them is negotiable:

1. **No secret, no processing.** A mailbox without a stored webhook secret
   rejects every event. The tempting alternative -- accept unsigned events
   until the customer configures signing -- is a window in which anybody who
   guesses a URL can suppress addresses.
2. **Verify before parsing.** The signature is checked against the raw body.
   Parsing first and verifying later means a malformed payload reaches a JSON
   parser on an unauthenticated path, and means the thing verified is not
   quite the thing acted on.
3. **Compare in constant time.** ``hmac.compare_digest`` throughout. A
   timing-leaky comparison on a public endpoint is a signature oracle.
4. **Reject replays.** A signature stays valid forever, so a captured request
   could be resent to re-apply its effect. A timestamp outside
   ``REPLAY_WINDOW`` is refused, and the idempotency constraint in
   ``event_models`` catches whatever gets through.

## Providers whose scheme is not implemented refuse, rather than pass

Amazon SES signs through SNS with an RSA certificate fetched from a URL in
the payload, which is a signature scheme *and* an SSRF surface, and getting
it wrong means trusting a certificate an attacker chose. It raises
``NotConfigured`` with an explanation, the same way Gmail does in 3.2 --
because a provider that silently accepts everything is worse than one that
plainly says it is not ready.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from django.utils import timezone

from apps.messaging.event_models import BounceKind, EventType, fingerprint
from apps.messaging.models import MailboxProvider

logger = structlog.get_logger(__name__)

#: How old a signed request may be. Five minutes is what Svix, Stripe and
#: most others use, and it is long enough to survive a slow retry while being
#: short enough that a captured request is useless by the time it is found.
REPLAY_WINDOW = timedelta(minutes=5)

#: A payload larger than this is refused unread. Provider events are a few
#: kilobytes; a megabyte of JSON on an unauthenticated endpoint is either a
#: mistake or an attempt.
MAX_PAYLOAD_BYTES = 256 * 1024


class WebhookRefused(Exception):
    """The request is not provably from the provider.

    One exception for every reason -- bad signature, missing header, stale
    timestamp -- and the caller returns one status for all of them. A caller
    that distinguished "wrong signature" from "no such mailbox" would be
    telling an attacker which tokens exist.
    """


class NotConfigured(WebhookRefused):
    """This provider's signing scheme is not implemented here."""


# --------------------------------------------------------------------------- #
# Signature verification
# --------------------------------------------------------------------------- #


def _fresh(timestamp: str | int | float, *, now: datetime | None = None) -> None:
    """Raise unless a unix timestamp is inside the replay window."""
    now = now or timezone.now()
    try:
        moment = datetime.fromtimestamp(int(float(timestamp)), tz=UTC)
    except (TypeError, ValueError) as exc:
        raise WebhookRefused("The signed timestamp is unreadable.") from exc

    if abs(now - moment) > REPLAY_WINDOW:
        raise WebhookRefused("The signed timestamp is outside the replay window.")


def verify_resend(*, body: bytes, headers: dict[str, str], secret: str) -> None:
    """Svix signing, which Resend uses.

    The signed content is ``id.timestamp.body``. The header carries one or
    more space-separated ``v1,<base64>`` values, because Svix supports secret
    rotation -- so a match against *any* of them is a pass, and all of them
    are compared in constant time.
    """
    svix_id = headers.get("svix-id") or headers.get("webhook-id") or ""
    stamp = headers.get("svix-timestamp") or headers.get("webhook-timestamp") or ""
    signatures = headers.get("svix-signature") or headers.get("webhook-signature") or ""
    if not (svix_id and stamp and signatures):
        raise WebhookRefused("Signature headers are missing.")

    _fresh(stamp)

    key = secret
    if key.startswith("whsec_"):
        key = key[len("whsec_") :]
    try:
        key_bytes = base64.b64decode(key)
    except Exception:
        # A secret that is not base64 is used as raw bytes rather than
        # rejected: providers have shipped both forms.
        key_bytes = secret.encode()

    signed = b".".join([svix_id.encode(), stamp.encode(), body])
    expected = base64.b64encode(hmac.new(key_bytes, signed, hashlib.sha256).digest()).decode()

    for candidate in signatures.split():
        _, _, value = candidate.partition(",")
        if value and hmac.compare_digest(value, expected):
            return
    raise WebhookRefused("The signature does not match.")


def verify_mailgun(*, body: bytes, headers: dict[str, str], secret: str) -> None:
    """Mailgun signs ``timestamp + token`` with HMAC-SHA256.

    The signature is over values inside the payload rather than over the body
    itself, which is weaker than it looks: the body is not covered. Nothing
    can be done about that from here, so the timestamp check carries more
    weight for this provider than for the others.
    """
    try:
        payload = json.loads(body or b"{}")
    except ValueError as exc:
        raise WebhookRefused("The payload is not JSON.") from exc

    signature = payload.get("signature") or {}
    stamp = str(signature.get("timestamp") or "")
    token = str(signature.get("token") or "")
    given = str(signature.get("signature") or "")
    if not (stamp and token and given):
        raise WebhookRefused("Signature fields are missing.")

    _fresh(stamp)

    expected = hmac.new(
        secret.encode(), f"{stamp}{token}".encode(), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(given, expected):
        raise WebhookRefused("The signature does not match.")


def verify_postmark(*, body: bytes, headers: dict[str, str], secret: str) -> None:
    """Postmark authenticates with HTTP basic auth rather than a signature.

    So the stored secret is the expected ``user:password`` pair, compared in
    constant time. Weaker than an HMAC over the body -- the request is
    authenticated but not integrity-protected -- and Postmark offers nothing
    better, so it is stated plainly here rather than implied to be equivalent.
    """
    header = headers.get("authorization") or ""
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic" or not encoded:
        raise WebhookRefused("Basic authentication is missing.")
    try:
        given = base64.b64decode(encoded).decode()
    except Exception as exc:
        raise WebhookRefused("The credentials are unreadable.") from exc

    if not hmac.compare_digest(given, secret):
        raise WebhookRefused("The credentials do not match.")


def verify_sendgrid(*, body: bytes, headers: dict[str, str], secret: str) -> None:
    """SendGrid signs ``timestamp + body`` with ECDSA over P-256.

    The stored secret is the base64 public key from the SendGrid console, so
    unlike the HMAC providers there is no shared secret to leak from our side.
    """
    signature = headers.get("x-twilio-email-event-webhook-signature") or ""
    stamp = headers.get("x-twilio-email-event-webhook-timestamp") or ""
    if not (signature and stamp):
        raise WebhookRefused("Signature headers are missing.")

    _fresh(stamp)

    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.serialization import load_der_public_key
    except ImportError as exc:  # pragma: no cover
        raise NotConfigured("Signature verification needs the cryptography package.") from exc

    try:
        key = load_der_public_key(base64.b64decode(secret))
    except Exception as exc:
        raise WebhookRefused("The stored public key is unusable.") from exc

    signed = stamp.encode() + body
    try:
        key.verify(base64.b64decode(signature), signed, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError) as exc:
        raise WebhookRefused("The signature does not match.") from exc


def verify_ses(*, body: bytes, headers: dict[str, str], secret: str) -> None:
    """Not implemented, and refusing rather than accepting.

    SES delivers through SNS, which signs with an RSA certificate fetched
    from a URL *inside the payload*. Implementing it means making an outbound
    request to an address an attacker partly controls -- the SSRF surface
    section 109 exists to close -- and validating that the certificate really
    belongs to Amazon. Done carelessly it is worse than no verification,
    because it looks like verification.
    """
    raise NotConfigured(
        "Amazon SES delivers events through SNS, whose signature scheme is not "
        "implemented on this deployment yet. Connect SES for sending and use "
        "another provider's webhooks, or ask for SNS support."
    )


VERIFIERS: dict[str, Any] = {
    MailboxProvider.RESEND: verify_resend,
    MailboxProvider.MAILGUN: verify_mailgun,
    MailboxProvider.POSTMARK: verify_postmark,
    MailboxProvider.SENDGRID: verify_sendgrid,
    MailboxProvider.SES: verify_ses,
}


def verify(*, provider: str, body: bytes, headers: dict[str, str], secret: str) -> None:
    """Raise ``WebhookRefused`` unless this request is provably from *provider*."""
    if len(body or b"") > MAX_PAYLOAD_BYTES:
        raise WebhookRefused("The payload is too large.")
    if not secret:
        # The rule that has no exception. See the module docstring.
        raise WebhookRefused("No webhook secret is stored for this mailbox.")

    verifier = VERIFIERS.get(provider)
    if verifier is None:
        raise NotConfigured(f"No webhook support for {provider!r} on this deployment.")

    verifier(body=body, headers={k.lower(): v for k, v in headers.items()}, secret=secret)


# --------------------------------------------------------------------------- #
# Normalising
# --------------------------------------------------------------------------- #


@dataclass
class InboundEvent:
    """One provider event, in this product's vocabulary."""

    event_type: str
    recipient: str
    occurred_at: datetime
    provider_event_id: str = ""
    provider_message_id: str = ""
    bounce_kind: str = ""
    detail: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


def _when(value: Any) -> datetime:
    """A provider timestamp as an aware datetime, defaulting to now.

    Defaults rather than raises: an event with an unparseable timestamp is
    still a real bounce, and discarding it would lose a suppression over a
    date format.
    """
    if isinstance(value, int | float):
        return datetime.fromtimestamp(value, tz=UTC)
    if isinstance(value, str) and value:
        text = value.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return timezone.now()
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return timezone.now()


#: Resend's event names.
_RESEND = {
    "email.sent": EventType.DELIVERED,
    "email.delivered": EventType.DELIVERED,
    "email.delivery_delayed": EventType.DEFERRED,
    "email.bounced": EventType.BOUNCED,
    "email.complained": EventType.COMPLAINED,
    "email.opened": EventType.OPENED,
    "email.clicked": EventType.CLICKED,
}

_SENDGRID = {
    "delivered": EventType.DELIVERED,
    "processed": EventType.DELIVERED,
    "bounce": EventType.BOUNCED,
    "blocked": EventType.BOUNCED,
    "deferred": EventType.DEFERRED,
    "dropped": EventType.DROPPED,
    "spamreport": EventType.COMPLAINED,
    "open": EventType.OPENED,
    "click": EventType.CLICKED,
    "unsubscribe": EventType.UNSUBSCRIBED,
    "group_unsubscribe": EventType.UNSUBSCRIBED,
}

_MAILGUN = {
    "delivered": EventType.DELIVERED,
    "failed": EventType.BOUNCED,
    "rejected": EventType.DROPPED,
    "complained": EventType.COMPLAINED,
    "opened": EventType.OPENED,
    "clicked": EventType.CLICKED,
    "unsubscribed": EventType.UNSUBSCRIBED,
}

_POSTMARK = {
    "delivery": EventType.DELIVERED,
    "bounce": EventType.BOUNCED,
    "spamcomplaint": EventType.COMPLAINED,
    "open": EventType.OPENED,
    "click": EventType.CLICKED,
    "subscriptionchange": EventType.UNSUBSCRIBED,
}

#: Postmark's bounce type names that mean the address is permanently dead.
#: Anything not named here is treated as soft, which is the safe direction:
#: a soft bounce costs a retry, a wrongly-hard one costs a prospect forever.
_POSTMARK_HARD = {"hardbounce", "bademailaddress", "manualsuppression", "unsubscribe"}


def _bounce_kind_from(text: str, *, severity: str = "") -> str:
    """Hard, soft or blocked, from whatever the provider called it."""
    lowered = f"{text} {severity}".lower()
    if any(word in lowered for word in ("permanent", "hard", "invalid", "nonexistent")):
        return BounceKind.HARD
    if any(word in lowered for word in ("block", "reputation", "spam", "policy")):
        return BounceKind.BLOCKED
    if any(word in lowered for word in ("transient", "temporary", "soft", "deferred", "full")):
        return BounceKind.SOFT
    return BounceKind.UNKNOWN


def normalise(*, provider: str, payload: dict[str, Any]) -> list[InboundEvent]:
    """A provider payload as a list of events in one vocabulary.

    Returns a list because some providers batch -- SendGrid posts an array --
    and returns an empty list for an event type this product does not track
    rather than raising. An unknown event is not an error; it is a provider
    adding a feature.
    """
    if provider == MailboxProvider.RESEND:
        return _normalise_resend(payload)
    if provider == MailboxProvider.MAILGUN:
        return _normalise_mailgun(payload)
    if provider == MailboxProvider.POSTMARK:
        return _normalise_postmark(payload)
    if provider == MailboxProvider.SENDGRID:
        return _normalise_sendgrid(payload)
    return []


def _normalise_resend(payload: dict[str, Any]) -> list[InboundEvent]:
    mapped = _RESEND.get(str(payload.get("type") or "").lower())
    if mapped is None:
        return []
    data = payload.get("data") or {}
    recipients = data.get("to") or []
    if isinstance(recipients, str):
        recipients = [recipients]
    bounce = data.get("bounce") or {}
    occurred = _when(payload.get("created_at") or data.get("created_at"))

    events: list[InboundEvent] = []
    for recipient in recipients or [""]:
        events.append(
            InboundEvent(
                event_type=mapped,
                recipient=recipient,
                occurred_at=occurred,
                provider_message_id=str(data.get("email_id") or ""),
                bounce_kind=(
                    _bounce_kind_from(str(bounce.get("type") or bounce.get("subType") or ""))
                    if mapped == EventType.BOUNCED
                    else ""
                ),
                detail=str(bounce.get("message") or data.get("subject") or "")[:500],
                raw=payload,
            )
        )
    return events


def _normalise_sendgrid(payload: dict[str, Any]) -> list[InboundEvent]:
    rows = payload if isinstance(payload, list) else payload.get("events") or [payload]
    events: list[InboundEvent] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        mapped = _SENDGRID.get(str(row.get("event") or "").lower())
        if mapped is None:
            continue
        events.append(
            InboundEvent(
                event_type=mapped,
                recipient=str(row.get("email") or ""),
                occurred_at=_when(row.get("timestamp")),
                provider_event_id=str(row.get("sg_event_id") or ""),
                provider_message_id=str(row.get("smtp-id") or row.get("sg_message_id") or ""),
                bounce_kind=(
                    _bounce_kind_from(
                        str(row.get("type") or ""), severity=str(row.get("event") or "")
                    )
                    if mapped == EventType.BOUNCED
                    else ""
                ),
                detail=str(row.get("reason") or row.get("response") or "")[:500],
                raw=row,
            )
        )
    return events


def _normalise_mailgun(payload: dict[str, Any]) -> list[InboundEvent]:
    data = payload.get("event-data") or payload
    mapped = _MAILGUN.get(str(data.get("event") or "").lower())
    if mapped is None:
        return []
    severity = str(data.get("severity") or "")
    if mapped == EventType.BOUNCED and severity.lower() == "temporary":
        mapped = EventType.DEFERRED

    delivery = data.get("delivery-status") or {}
    headers = (data.get("message") or {}).get("headers") or {}
    return [
        InboundEvent(
            event_type=mapped,
            recipient=str(data.get("recipient") or ""),
            occurred_at=_when(data.get("timestamp")),
            provider_event_id=str(data.get("id") or ""),
            provider_message_id=str(headers.get("message-id") or ""),
            bounce_kind=(
                _bounce_kind_from(str(delivery.get("message") or ""), severity=severity)
                if mapped == EventType.BOUNCED
                else ""
            ),
            detail=str(delivery.get("message") or data.get("reason") or "")[:500],
            raw=payload,
        )
    ]


def _normalise_postmark(payload: dict[str, Any]) -> list[InboundEvent]:
    record = str(payload.get("RecordType") or "").lower()
    mapped = _POSTMARK.get(record)
    if mapped is None:
        return []

    bounce_type = str(payload.get("Type") or "").lower()
    kind = ""
    if mapped == EventType.BOUNCED:
        kind = BounceKind.HARD if bounce_type in _POSTMARK_HARD else BounceKind.SOFT
        if "block" in bounce_type or "spam" in bounce_type:
            kind = BounceKind.BLOCKED

    return [
        InboundEvent(
            event_type=mapped,
            recipient=str(payload.get("Email") or payload.get("Recipient") or ""),
            occurred_at=_when(
                payload.get("BouncedAt") or payload.get("DeliveredAt") or payload.get("ReceivedAt")
            ),
            provider_event_id=str(payload.get("ID") or ""),
            provider_message_id=str(payload.get("MessageID") or ""),
            bounce_kind=kind,
            detail=str(payload.get("Description") or payload.get("Details") or "")[:500],
            raw=payload,
        )
    ]


def identify(event: InboundEvent, *, provider: str) -> str:
    """The id this event is stored under.

    The provider's own where there is one, a content fingerprint otherwise.
    Postmark's delivery events and some SES notifications carry none, and
    without a fallback a retry would be indistinguishable from a second
    bounce.
    """
    return event.provider_event_id or fingerprint(
        provider=provider,
        event_type=event.event_type,
        recipient=event.recipient,
        occurred_at=event.occurred_at,
        provider_message_id=event.provider_message_id,
    )


__all__ = [
    "MAX_PAYLOAD_BYTES",
    "REPLAY_WINDOW",
    "VERIFIERS",
    "InboundEvent",
    "NotConfigured",
    "WebhookRefused",
    "identify",
    "normalise",
    "verify",
    "verify_mailgun",
    "verify_postmark",
    "verify_resend",
    "verify_sendgrid",
    "verify_ses",
]
