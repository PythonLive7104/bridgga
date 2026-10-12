"""Acting on what a provider told us (PRD sections 39, 63 and 64).

Storing an event is the easy half. This is the half with consequences: a
complaint suppresses somebody permanently, a hard bounce does too, and both
move a reputation figure that decides whether a mailbox keeps sending.

**Every consequence is applied exactly once.** The uniqueness constraint in
``event_models`` stops a replayed event being stored twice, and
``applied_at`` stops an event that was stored before a crash being applied
twice on retry. Those are different failures: the first is the provider
sending again, the second is us failing midway. A counter that drifts upward
on retries would quietly cross the 0.3% complaint threshold and pause a
healthy mailbox.

**A complaint is an opt-out.** Section 63 treats a request to be left alone
as a compliance matter however it was expressed, and pressing the spam button
expresses it unambiguously. It suppresses before anything else happens, and
the suppression reason is ``COMPLAINED``, which is in ``PERMANENT_REASONS``
and so cannot be lifted by a later re-import.

**A soft bounce suppresses nobody.** A full mailbox on Tuesday is not a
reason to lose a prospect forever, and the normaliser defaults an unclear
bounce to soft for that reason -- the cost of a wrong soft is a retry, the
cost of a wrong hard is a real buyer who can never be contacted again.

**The counters are recomputed, not incremented.** ``bounced_total`` is a
``COUNT`` over stored events rather than a column that gets ``+= 1``. An
incremented column cannot be repaired after a bug without somebody deciding
what it should have been; a count is always right by construction, and the
events it counts are the audit trail for the number.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import structlog
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.messaging.event_models import (
    REPUTATION_EVENTS,
    BounceKind,
    EventType,
    MessageEvent,
)
from apps.messaging.webhooks import InboundEvent, identify

logger = structlog.get_logger(__name__)

#: Which suppression reason each event implies.
SUPPRESSION_REASONS: dict[str, str] = {
    EventType.COMPLAINED: "complained",
    EventType.UNSUBSCRIBED: "unsubscribed",
    EventType.BOUNCED: "bounced",
}

#: Which contact status each event implies for the person (section 60).
CONTACT_STATUSES: dict[str, str] = {
    EventType.COMPLAINED: "unsubscribed",
    EventType.UNSUBSCRIBED: "unsubscribed",
    EventType.BOUNCED: "bounced",
}


@dataclass
class IngestReport:
    """What one webhook delivery did."""

    stored: int = 0
    #: Already seen. The normal case for a provider retry, not an error.
    duplicates: int = 0
    #: Event types this product does not track.
    ignored: int = 0
    suppressed: list[str] = field(default_factory=list)
    unmatched: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "stored": self.stored,
            "duplicates": self.duplicates,
            "ignored": self.ignored,
            "suppressed": len(self.suppressed),
            "unmatched": self.unmatched,
        }


def _find_message(*, organization: Any, event: InboundEvent) -> Any:
    """The message this event is about, if we recorded one.

    Matched on the provider's message id, which ``scheduler.send_one`` stores
    when the provider accepts a message. Falls back to the most recent message
    to that address from this organization: Mailgun reports a ``Message-Id``
    header rather than the id it returned on submission, so the ids do not
    always line up.
    """
    from apps.campaigns.models import Message

    if event.provider_message_id:
        match = Message.all_objects.filter(
            organization=organization, provider_message_id=event.provider_message_id
        ).first()
        if match is not None:
            return match
        # Mailgun's header form, angle brackets and all.
        stripped = event.provider_message_id.strip("<>")
        if stripped != event.provider_message_id:
            match = Message.all_objects.filter(
                organization=organization, provider_message_id=stripped
            ).first()
            if match is not None:
                return match

    if event.recipient:
        return (
            Message.all_objects.filter(
                organization=organization,
                to_address__iexact=event.recipient,
                sent_at__isnull=False,
            )
            .order_by("-sent_at")
            .first()
        )
    return None


def _find_person(*, organization: Any, address: str) -> Any:
    from apps.contacts.models import Person

    if not address:
        return None
    return Person.all_objects.filter(organization=organization, email__iexact=address).first()


def recount(mailbox: Any) -> Any:
    """Recompute this mailbox's reputation figures from stored events.

    A count rather than a running total. An incremented column cannot be
    repaired after a bug without somebody deciding what it should have been;
    this is right by construction and the events behind it are the audit
    trail for the number.
    """
    from apps.campaigns.models import ATTEMPTED_STATUSES, Message
    from apps.messaging.models import MailboxConnection

    sent = Message.all_objects.filter(
        mailbox=mailbox, status__in=ATTEMPTED_STATUSES
    ).count()
    bounced = (
        MessageEvent.all_objects.filter(mailbox=mailbox, event_type=EventType.BOUNCED)
        .values("recipient")
        .distinct()
        .count()
    )
    complained = (
        MessageEvent.all_objects.filter(mailbox=mailbox, event_type=EventType.COMPLAINED)
        .values("recipient")
        .distinct()
        .count()
    )

    # Counted per recipient, not per event: one address that bounces on three
    # messages is one bad address, and counting it three times would make a
    # small list look like a bought one.
    MailboxConnection.all_objects.filter(pk=mailbox.pk).update(
        sent_total=sent,
        bounced_total=bounced,
        complained_total=complained,
        last_event_at=timezone.now(),
    )
    mailbox.refresh_from_db(
        fields=["sent_total", "bounced_total", "complained_total", "last_event_at"]
    )
    return mailbox


def apply_effects(event: MessageEvent) -> list[str]:
    """Do what this event means, once.

    Returns the addresses it suppressed. Guarded by ``applied_at`` so a
    retried ingestion of an event that was stored before a crash does not
    suppress twice or move a figure again.
    """
    from apps.compliance import services as compliance

    if event.applied_at is not None:
        return []

    suppressed: list[str] = []
    if event.suppresses and event.recipient:
        reason = SUPPRESSION_REASONS.get(event.event_type, "manual")
        compliance.suppress(
            organization=event.organization,
            address=event.recipient,
            reason=reason,
            source=f"{event.provider} webhook",
            person=event.person,
            evidence={
                "event": event.event_type,
                "bounce_kind": event.bounce_kind,
                "detail": event.detail,
                "provider_event_id": event.provider_event_id,
                "occurred_at": event.occurred_at.isoformat(),
            },
            suppressed_at=event.occurred_at,
        )
        suppressed.append(event.recipient)

    # The contact status, so prospect lists and enrolment see it too. A
    # soft bounce deliberately does not touch it.
    status = CONTACT_STATUSES.get(event.event_type)
    if status and event.person is not None and event.suppresses:
        from apps.contacts.models import Person

        Person.all_objects.filter(pk=event.person.pk).update(
            email_status=status, updated_at=timezone.now()
        )

    # End the enrolment behind the message, so the rest of the sequence is
    # not merely blocked one message at a time.
    if event.suppresses and event.message is not None:
        from apps.campaigns.models import EnrollmentStatus

        enrollment = event.message.enrollment
        if enrollment is not None and enrollment.is_open:
            enrollment.finish(
                EnrollmentStatus.BOUNCED
                if event.event_type == EventType.BOUNCED
                else EnrollmentStatus.UNSUBSCRIBED,
                f"{event.get_event_type_display()}: {event.detail or 'reported by the provider'}"[
                    :255
                ],
            )

    MessageEvent.all_objects.filter(pk=event.pk).update(applied_at=timezone.now())
    return suppressed


def ingest(
    *, mailbox: Any, events: list[InboundEvent], provider: str = ""
) -> IngestReport:
    """Store and act on a batch of provider events.

    Each event is handled in its own transaction. One malformed event in a
    SendGrid batch of fifty must not lose the other forty-nine -- and because
    the provider will retry the whole batch, the ones that succeeded have to
    be durable before the failure happens.
    """
    provider = provider or mailbox.provider
    organization = mailbox.organization
    report = IngestReport()

    for inbound in events:
        if not inbound.event_type:
            report.ignored += 1
            continue

        event_id = identify(inbound, provider=provider)
        message = _find_message(organization=organization, event=inbound)
        person = _find_person(organization=organization, address=inbound.recipient)
        if message is None:
            report.unmatched += 1

        try:
            with transaction.atomic():
                event = MessageEvent.all_objects.create(
                    organization=organization,
                    mailbox=mailbox,
                    message=message,
                    person=person or (message.person if message is not None else None),
                    event_type=inbound.event_type,
                    bounce_kind=inbound.bounce_kind or "",
                    provider=provider,
                    provider_event_id=event_id,
                    provider_message_id=inbound.provider_message_id[:255],
                    recipient=inbound.recipient[:254],
                    occurred_at=inbound.occurred_at,
                    detail=inbound.detail[:500],
                    raw=inbound.raw,
                )
        except IntegrityError:
            # The uniqueness constraint did its job: a provider retry, which
            # is the normal case and not an error to the caller.
            report.duplicates += 1
            continue

        report.stored += 1
        report.suppressed.extend(apply_effects(event))

    if report.stored:
        recount(mailbox)

    logger.info(
        "events_ingested",
        organization_id=str(organization.public_id),
        mailbox=mailbox.email_address,
        provider=provider,
        **report.as_dict(),
    )
    return report


def reputation(mailbox: Any) -> dict[str, Any]:
    """The mailbox's delivery health, in numbers and in words.

    The words come from ``MailboxConnection.reputation_warning``, which stays
    silent below fifty sent -- one bounce in three is not a 33% bounce rate,
    and a warning on that noise is a warning somebody learns to ignore.
    """
    recent = MessageEvent.all_objects.filter(
        mailbox=mailbox, event_type__in=REPUTATION_EVENTS
    ).order_by("-occurred_at")[:20]

    return {
        "sent": mailbox.sent_total,
        "bounced": mailbox.bounced_total,
        "complained": mailbox.complained_total,
        "bounce_rate": mailbox.bounce_rate,
        "complaint_rate": mailbox.complaint_rate,
        "warning": mailbox.reputation_warning,
        "hard_bounces": MessageEvent.all_objects.filter(
            mailbox=mailbox,
            event_type=EventType.BOUNCED,
            bounce_kind=BounceKind.HARD,
        ).count(),
        "blocked": MessageEvent.all_objects.filter(
            mailbox=mailbox,
            event_type=EventType.BOUNCED,
            bounce_kind=BounceKind.BLOCKED,
        ).count(),
        "last_event_at": mailbox.last_event_at,
        "recent": [
            {
                "event": entry.event_type,
                "recipient": entry.recipient,
                "detail": entry.detail,
                "occurred_at": entry.occurred_at,
            }
            for entry in recent
        ],
    }


__all__ = [
    "CONTACT_STATUSES",
    "SUPPRESSION_REASONS",
    "IngestReport",
    "apply_effects",
    "ingest",
    "recount",
    "reputation",
]
