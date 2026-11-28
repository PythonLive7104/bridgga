"""Threading a reply and acting on it (PRD sections 42, 43 and 63).

## Matching, by descending certainty

``In-Reply-To`` against a Message-ID we generated is exact: 3.8 stamps
``Message.rfc_message_id`` at plan time from the row's own ``public_id``, so
the header resolves to one message with no ambiguity. ``References`` is the
same proof one hop further up the thread.

Below that the strategies are guesses, and they are ordered so the strongest
available one wins: subject-and-sender, then sender alone against something
sent recently. Each is recorded on the row, because a mis-threaded reply is
far easier to explain when the product can say why it made the link.

**Only a certain match stops a sequence.** A guess is good enough to put a
reply in the inbox next to a thread; it is not good enough to cancel the
follow-ups somebody approved. Getting that wrong in the stopping direction
means a prospect who never answered quietly drops out of a campaign, which
nobody notices.

## What a reply does

In order, and the order matters:

1. **An opt-out is honoured first.** Section 63 treats a request to be left
   alone as a compliance matter however it is expressed, and some people
   reply "remove me" instead of clicking a link. It suppresses regardless of
   whether the thread could be matched, because the request is about the
   person and not about the campaign.
2. **A human reply stops the sequence** -- the behaviour ``stop_on_reply``
   promises, which until now had nothing to trigger it.
3. **A machine reply does neither**, and is stored.

An out-of-office that also contains an opt-out is both: the suppression
stands, the sequence stops on the suppression rather than on the "reply".

**Every one of those decisions is made on a fact, and none of them waits for
a model.** Section 42's classifier runs afterwards, on a worker, and labels
the reply for the inbox to sort on. It is queued here and nothing in this
module reads its answer -- a reply that arrives while the AI provider is down
still suppresses, still stops its sequence and still appears in the inbox,
with the label missing. The one thing a label may add is a suppression the
regex above did not match; see ``classification`` and ADR 0020.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import structlog
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.messaging import parsing
from apps.messaging.conversation_models import (
    CERTAIN_STRATEGIES,
    Conversation,
    ConversationState,
    InboundMessage,
    MatchStrategy,
)

logger = structlog.get_logger(__name__)

#: How far back the guessing strategies will look. Beyond this, a message
#: from an address we once emailed is a new conversation rather than a reply
#: to a campaign from last spring.
MATCH_WINDOW = timedelta(days=90)


@dataclass
class Inbound:
    """One arrived email, before it has been threaded."""

    rfc_message_id: str
    from_address: str
    subject: str = ""
    body: str = ""
    from_name: str = ""
    to_address: str = ""
    in_reply_to: str = ""
    references: str = ""
    received_at: Any = None
    headers: dict[str, str] = field(default_factory=dict)
    source: str = ""


@dataclass
class Match:
    message: Any = None
    strategy: str = MatchStrategy.UNMATCHED

    @property
    def certain(self) -> bool:
        return self.strategy in CERTAIN_STRATEGIES


def find_message(*, organization: Any, mailbox: Any, inbound: Inbound) -> Match:
    """Which message this answers, and how sure we are.

    Tries the strategies in order of certainty and stops at the first hit, so
    a reply that carries proper headers is never threaded by guesswork.
    """
    from apps.campaigns.models import Message

    sent = Message.all_objects.filter(organization=organization, sent_at__isnull=False)

    # 1. The exact one.
    for candidate in parsing.parse_message_ids(inbound.in_reply_to):
        match = sent.filter(rfc_message_id=candidate).first()
        if match is not None:
            return Match(match, MatchStrategy.IN_REPLY_TO)

    # 2. Up the chain. Reversed, because the last entry in References is the
    #    most recent message and therefore the one being answered.
    for candidate in reversed(parsing.parse_message_ids(inbound.references)):
        match = sent.filter(rfc_message_id=candidate).first()
        if match is not None:
            return Match(match, MatchStrategy.REFERENCES)

    recent = sent.filter(
        to_address__iexact=inbound.from_address,
        sent_at__gte=(inbound.received_at or timezone.now()) - MATCH_WINDOW,
    ).order_by("-sent_at")

    # 3. The subject agrees once the Re: prefixes are stripped.
    normalised = parsing.normalise_subject(inbound.subject)
    if normalised:
        for candidate in recent[:20]:
            if parsing.normalise_subject(candidate.subject) == normalised:
                return Match(candidate, MatchStrategy.SUBJECT_AND_SENDER)

    # 4. Only the address. Enough to show the reply beside the thread, not
    #    enough to cancel anybody's follow-ups.
    newest = recent.first()
    if newest is not None:
        return Match(newest, MatchStrategy.SENDER_ONLY)

    return Match()


def conversation_for(
    *, organization: Any, mailbox: Any, person: Any, match: Match, inbound: Inbound
) -> Any:
    """The thread this belongs in, creating it if this is the first reply.

    Keyed on the person and the mailbox rather than the campaign: somebody
    emailed by two campaigns who answers once has had one conversation with
    the business.
    """
    message = match.message
    conversation, created = Conversation.all_objects.get_or_create(
        organization=organization,
        person=person,
        mailbox=mailbox,
        defaults={
            "company": getattr(person, "company", None),
            "campaign": message.campaign if message is not None else None,
            "subject": parsing.normalise_subject(inbound.subject)[:500]
            or (message.subject[:500] if message is not None else ""),
            "matched_by": match.strategy,
            "first_sent_at": message.sent_at if message is not None else None,
            "last_outbound_at": message.sent_at if message is not None else None,
        },
    )
    if created:
        logger.info(
            "conversation_opened",
            organization_id=str(organization.public_id),
            person=person.email,
            matched_by=match.strategy,
        )
    return conversation


def _person_for(*, organization: Any, inbound: Inbound, match: Match) -> Any:
    from apps.contacts.models import Person

    if match.message is not None and match.message.person_id:
        return match.message.person
    return Person.all_objects.filter(
        organization=organization, email__iexact=inbound.from_address
    ).first()


@dataclass
class InboundReport:
    stored: int = 0
    duplicates: int = 0
    #: Arrived from somebody we have no record of. Kept and shown unattached.
    unknown_sender: int = 0
    machine: int = 0
    replies: int = 0
    #: Opportunities opened because somebody wrote back (section 44).
    opportunities: int = 0
    suppressed: list[str] = field(default_factory=list)
    stopped: int = 0
    #: Handed to the classifier (section 42). Queued, not labelled: the label
    #: arrives on a worker and this count says how many were asked for.
    queued: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "stored": self.stored,
            "duplicates": self.duplicates,
            "unknown_sender": self.unknown_sender,
            "machine": self.machine,
            "replies": self.replies,
            "suppressed": len(self.suppressed),
            "stopped": self.stopped,
            "queued": self.queued,
            "opportunities": self.opportunities,
        }


def record(*, mailbox: Any, inbound: Inbound) -> tuple[Any, bool]:
    """Store one arrived email. Returns ``(row, created)``.

    Idempotent on the sender's Message-ID: a mailbox re-synced from IMAP
    offers the same message again, and an inbound webhook can be retried.
    Without that, one reply would stop a sequence, then stop it again, and the
    inbox would show a thread answered twice.
    """
    organization = mailbox.organization
    inbound.received_at = inbound.received_at or timezone.now()

    match = find_message(organization=organization, mailbox=mailbox, inbound=inbound)
    person = _person_for(organization=organization, inbound=inbound, match=match)

    machine = parsing.detect_machine(
        headers=inbound.headers,
        subject=inbound.subject,
        from_address=inbound.from_address,
    )
    new_text = parsing.strip_quote(inbound.body)
    opt_out = parsing.detect_opt_out(new_text)

    conversation = None
    if person is not None:
        conversation = conversation_for(
            organization=organization,
            mailbox=mailbox,
            person=person,
            match=match,
            inbound=inbound,
        )

    try:
        with transaction.atomic():
            row = InboundMessage.all_objects.create(
                organization=organization,
                mailbox=mailbox,
                conversation=conversation,
                person=person,
                replying_to=match.message if match.certain else None,
                rfc_message_id=inbound.rfc_message_id[:255],
                in_reply_to=inbound.in_reply_to[:255],
                references=inbound.references,
                from_address=inbound.from_address[:254],
                from_name=inbound.from_name[:200],
                to_address=(inbound.to_address or mailbox.email_address)[:254],
                subject=inbound.subject[:500],
                body=inbound.body,
                new_text=new_text,
                is_human=not machine.is_machine,
                auto_reply_kind=machine.kind[:24],
                opt_out_detected=bool(opt_out),
                matched_by=match.strategy,
                source=inbound.source[:16],
                received_at=inbound.received_at,
                raw_headers=inbound.headers,
            )
    except IntegrityError:
        return None, False

    return row, True


def apply_effects(row: Any) -> dict[str, Any]:
    """Act on a stored reply, in the order section 63 requires.

    The opt-out first and unconditionally, then the sequence stop -- and only
    on a human reply that was threaded with certainty.
    """
    from apps.campaigns import services as campaign_services
    from apps.compliance import services as compliance

    result: dict[str, Any] = {"suppressed": "", "stopped": False, "opportunity": ""}

    if row.opt_out_detected and row.from_address:
        # Before anything else, and regardless of whether the thread could
        # be matched: the request is about the person, not the campaign.
        compliance.suppress(
            organization=row.organization,
            address=row.from_address,
            reason="unsubscribed",
            source=f"{row.source or 'inbound'} reply",
            person=row.person,
            evidence={
                "message_id": row.rfc_message_id,
                "received_at": row.received_at.isoformat(),
                "quote": parsing.first_paragraph(row.new_text)[:400],
            },
            suppressed_at=row.received_at,
        )
        result["suppressed"] = row.from_address

    # A machine never stops a sequence. Neither does a guess: cancelling
    # approved follow-ups on a maybe means a prospect who never answered
    # drops out silently, and nobody notices.
    if row.is_human and row.matched_with_certainty and row.replying_to is not None:
        enrollment = row.replying_to.enrollment
        if enrollment is not None and enrollment.is_open:
            campaign_services.record_reply(
                enrollment=enrollment,
                reason=f"Replied on {row.received_at:%d %b}.",
            )
            result["stopped"] = True

    if row.is_human:
        _mark_engaged(row)
        # Somebody wrote back, which is a fact rather than a reading, so it
        # opens an opportunity (section 44). Deliberately on `is_human` and
        # not on the section 42 label: a label is an interpretation and ADR
        # 0020 keeps those out of decisions. An out-of-office opens nothing.
        result["opportunity"] = _open_opportunity(row)

    if row.conversation is not None:
        _touch(row)

    return result


def _open_opportunity(row: Any) -> str:
    """Put a replying person in the pipeline, and never fail ingestion for it.

    Returns the opportunity's public id, or "" when none was opened -- which
    includes the ordinary case of one already being open with this person.
    """
    from apps.pipeline import services as pipeline_services

    opened = pipeline_services.open_from_reply(inbound=row)
    if not opened.ok:
        return ""
    return str(opened.opportunity.public_id) if opened.created else ""


def queue_classification(row: Any) -> None:
    """Ask for a label on one stored reply (section 42).

    **After the commit, not inside it.** The worker is handed a primary key
    and looks the row up itself, so a task dispatched inside the transaction
    that created the row races it: on a fast broker the worker wins, finds
    nothing, and logs an unknown message while the reply it was about commits
    a moment later. ``on_commit`` makes that impossible rather than unlikely.

    The cost of the callback never firing -- a rolled-back transaction, a
    worker restart between commit and dispatch -- is a reply with no label,
    which ``classify_pending_replies`` sweeps up. That is why the sweep
    exists; a dispatch that can be lost needs something that notices.

    Never raises. A broker that is down must not fail reply ingestion: the
    reply is stored and the sweep will label it.
    """
    from apps.messaging import tasks

    def dispatch() -> None:
        try:
            tasks.classify_inbound.delay(row.pk)
        except Exception as exc:  # a broker problem is not an ingestion problem
            logger.warning(
                "classification_not_queued",
                inbound_id=row.pk,
                error=f"{type(exc).__name__}: {exc}"[:200],
            )

    transaction.on_commit(dispatch)


def _mark_engaged(row: Any) -> None:
    """Move the lead to "replied" (section 60).

    Without this the inbox says somebody answered and the prospect list still
    shows them as merely enrolled -- two screens disagreeing about the same
    fact, which is the kind of thing that makes a customer stop trusting
    either. Only ever moves forward: a lead already qualified or disqualified
    by a human is not demoted by an email arriving.
    """
    from apps.leads.models import Lead, LeadStatus

    if row.person_id is None:
        return

    Lead.all_objects.filter(
        organization_id=row.organization_id,
        person_id=row.person_id,
        status__in={LeadStatus.NEW, LeadStatus.RESEARCHING, LeadStatus.ENROLLED},
    ).update(
        status=LeadStatus.ENGAGED,
        last_activity_at=row.received_at,
        updated_at=timezone.now(),
    )


def _touch(row: Any) -> None:
    """Keep the conversation's counters and state in step with its messages."""
    conversation = row.conversation
    inbound = InboundMessage.all_objects.filter(conversation=conversation)

    conversation.inbound_count = inbound.count()
    conversation.human_inbound_count = inbound.filter(is_human=True).count()
    conversation.last_inbound_at = row.received_at

    if conversation.state != ConversationState.CLOSED:
        # A machine message leaves the thread waiting: an out-of-office is
        # not somebody needing a response, and marking it as one fills the
        # inbox with work that does not exist.
        if row.is_human:
            conversation.state = ConversationState.NEEDS_RESPONSE
    conversation.save(
        update_fields=[
            "inbound_count",
            "human_inbound_count",
            "last_inbound_at",
            "state",
            "updated_at",
        ]
    )


def ingest(*, mailbox: Any, messages: list[Inbound]) -> InboundReport:
    """Store and act on a batch of arrived email."""
    report = InboundReport()

    for inbound in messages:
        if not inbound.rfc_message_id or not inbound.from_address:
            continue

        row, created = record(mailbox=mailbox, inbound=inbound)
        if not created:
            report.duplicates += 1
            continue

        report.stored += 1
        if row.person is None:
            report.unknown_sender += 1
        if not row.is_human:
            report.machine += 1
        else:
            report.replies += 1

        outcome = apply_effects(row)
        if outcome["suppressed"]:
            report.suppressed.append(outcome["suppressed"])
        if outcome["stopped"]:
            report.stopped += 1
        if outcome["opportunity"]:
            report.opportunities += 1

        queue_classification(row)
        report.queued += 1

    if report.stored:
        from apps.messaging.models import MailboxConnection

        MailboxConnection.all_objects.filter(pk=mailbox.pk).update(last_event_at=timezone.now())

    logger.info(
        "inbound_ingested",
        organization_id=str(mailbox.organization.public_id),
        mailbox=mailbox.email_address,
        **report.as_dict(),
    )
    return report


__all__ = [
    "MATCH_WINDOW",
    "Inbound",
    "InboundReport",
    "Match",
    "apply_effects",
    "conversation_for",
    "find_message",
    "ingest",
    "queue_classification",
    "record",
]
