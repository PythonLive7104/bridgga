"""Briefing somebody before they reply (PRD sections 43 and 8.4).

Section 43 asks for three things on a conversation: a summary, a recommended
response and a next action. Two of them are safe. The third is a draft reply
to a real person who is now in a conversation with this business, and that
makes it the second most dangerous output in the product after the cold
message itself.

## A model writing a sales reply promises things

Asked to answer somebody who said "how much is it?", a model produces a
number. Asked about availability, it offers Tuesday. Asked for a case study,
it says one is attached. None of those were authorised and all of them are
fluent.

So ``verify_draft`` rejects the whole draft on any of them: a figure that is
not already in the thread or the seller's own description, a specific date or
time, a claim that something is attached or already sent, a discount. The
thread is then shown with a summary and no draft -- which is a small
inconvenience next to a customer having to retract a price they do not
charge.

Rejected rather than edited, for the same reason as 3.4: a reply with its
promise deleted is a reply nobody wrote, and the gap is exactly where the
recipient's question was.

## Nothing here can send

There is no send path in this module and none in 3.9's API. ``draft_reply`` is
text returned to a screen for a person to read, edit and send themselves
through their own mailbox. Section 8.4 keeps the human in the loop and section
41 puts autonomous replying behind an approved knowledge base, a communication
policy and an audit trail -- which is Phase 7, not this.

## The brief is cached, and regenerated on a new reply

A paid model call per page view would bill a customer for scrolling an inbox.
The brief is stored on the conversation with the inbound count it was written
against, so it is reused until something new arrives.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import structlog
from django.utils import timezone

from apps.ai import language as ai_language
from apps.ai.runner import run_prompt
from apps.ai.schemas import ConversationBrief, NextAction

logger = structlog.get_logger(__name__)

#: Figures that assert something. Bare one- and two-digit numbers are allowed
#: through -- "two things", "15 minutes" -- for the same reason as 3.4: a
#: draft cannot be written without them and demanding a source would reject
#: every sensible reply.
NUMERIC_CLAIM = re.compile(
    r"(?:\d[\d,]*\.?\d*\s?%"
    r"|(?:[$£€]|NGN|KES|ZAR|GHS|USD)\s?\d[\d,]*\.?\d*"
    r"|\b\d[\d,]*\s?(?:k|m|bn)\b"
    r"|\b\d{3,}(?:[,.]\d+)*\b)",
    re.IGNORECASE,
)

#: A specific time offered as if it were available. Booking is section 45 and
#: needs a calendar; until then a draft that proposes Tuesday at 3 is a draft
#: that double-books somebody.
TIME_COMMITMENT = re.compile(
    r"\b("
    r"mon|tues|wednes|thurs|fri|satur|sun)day\b"
    r"|\b\d{1,2}\s?(?:am|pm)\b"
    r"|\b(?:tomorrow|next week|this afternoon|this morning)\b",
    re.IGNORECASE,
)

#: Claims about things that do not exist, in the forms a model reaches for.
FALSE_CLAIMS = (
    "attached",
    "i've attached",
    "please find",
    "as promised",
    "i have sent",
    "i already sent",
    "you should have received",
    "our pricing is",
    "the price is",
    "it costs",
    "we can offer you a discount",
    "free of charge",
    "no obligation trial",
    "guaranteed",
    "money back",
)

#: The tells, shared with 3.4 so one list governs every message a customer's
#: name goes on.
from apps.campaigns.personalization import FALSE_FAMILIARITY, TELLS  # noqa: E402


@dataclass
class DraftVerdict:
    accepted: bool
    problems: list[str] = field(default_factory=list)

    @property
    def reason(self) -> str:
        return " ".join(self.problems)[:400]


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().lower()


def verify_draft(brief: ConversationBrief, *, source: str) -> DraftVerdict:
    """Whether the draft reply is safe to put in front of a salesperson.

    ``source`` is the thread plus the seller's own description: the only
    material a figure or a claim may come from.
    """
    draft = (brief.draft_reply or "").strip()
    if not draft:
        # An empty draft is a valid answer, and the correct one when the
        # thread needs a human.
        return DraftVerdict(accepted=True)

    problems: list[str] = []
    haystack = _normalise(source)
    lowered = _normalise(draft)

    for found in NUMERIC_CLAIM.findall(draft):
        if _normalise(found) not in haystack:
            problems.append(f"'{found.strip()}' is a figure that is not in the thread.")

    found_time = TIME_COMMITMENT.search(draft)
    if found_time and _normalise(found_time.group(0)) not in haystack:
        problems.append(f"'{found_time.group(0)}' offers a specific time, which needs a calendar.")

    for phrase in FALSE_CLAIMS:
        if phrase in lowered:
            problems.append(f"Promises something nobody authorised: '{phrase}'.")

    for phrase in FALSE_FAMILIARITY + TELLS:
        if phrase in lowered:
            problems.append(f"Contains '{phrase}'.")

    if brief.next_action in {NextAction.NEEDS_A_HUMAN, NextAction.CLOSE}:
        problems.append("A draft was written for a thread that needs a human or should be closed.")

    return DraftVerdict(accepted=not problems, problems=problems)


# --------------------------------------------------------------------------- #
# The thread
# --------------------------------------------------------------------------- #


@dataclass
class ThreadEntry:
    """One message in a thread, either direction."""

    direction: str
    at: Any
    subject: str
    text: str
    is_human: bool = True
    auto_reply_kind: str = ""
    personalized: bool = False
    #: Section 42's label on an inbound entry, with its reasoning. Blank on
    #: everything we sent -- a label is a reading of what somebody else
    #: wrote, and putting one on our own message would be marking our own
    #: homework.
    category: str = ""
    category_confidence: str = ""
    category_reasoning: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "direction": self.direction,
            "at": self.at,
            "subject": self.subject,
            "text": self.text,
            "is_human": self.is_human,
            "auto_reply_kind": self.auto_reply_kind,
            "personalized": self.personalized,
            "category": self.category,
            "category_confidence": self.category_confidence,
            "category_reasoning": self.category_reasoning,
        }


def thread(conversation: Any) -> list[ThreadEntry]:
    """Both sides of a conversation, oldest first.

    Derived rather than denormalised. Outbound messages belong to an
    enrolment and a campaign; a ``conversation`` foreign key on them would
    have to be backfilled when a thread opens -- conversations are created on
    the first *reply*, after the sending happened -- and a backfill is a thing
    that can be half done. Two queries and a merge is always right.
    """
    from apps.campaigns.models import Message

    entries: list[ThreadEntry] = []

    outbound = Message.all_objects.filter(
        organization_id=conversation.organization_id,
        person_id=conversation.person_id,
        mailbox_id=conversation.mailbox_id,
        sent_at__isnull=False,
    ).order_by("sent_at")
    for message in outbound:
        entries.append(
            ThreadEntry(
                direction="out",
                at=message.sent_at,
                subject=message.subject,
                text=message.body,
                personalized=message.personalized,
            )
        )

    for row in conversation.inbound.order_by("received_at"):
        entries.append(
            ThreadEntry(
                direction="in",
                at=row.received_at,
                subject=row.subject,
                # The new text, not the body: the body contains our own
                # message quoted back, and a thread view that showed it
                # would repeat every earlier entry inside the latest one.
                text=row.new_text or row.body,
                is_human=row.is_human,
                auto_reply_kind=row.auto_reply_kind,
                category=row.category,
                category_confidence=row.category_confidence,
                category_reasoning=row.category_reasoning,
            )
        )

    return sorted(entries, key=lambda entry: entry.at or timezone.now())


def build_context(conversation: Any) -> str:
    """Everything the model may draw on, and the only source for a figure."""
    from apps.intelligence.research_models import ProspectResearch

    parts: list[str] = ["THE PROSPECT"]
    person = conversation.person
    parts.append(f"Name: {person.full_name or person.first_name or person.email}")
    if person.job_title:
        parts.append(f"Job title: {person.job_title}")
    if conversation.company is not None:
        parts.append(f"Company: {conversation.company.name}")
        if conversation.company.industry:
            parts.append(f"Industry: {conversation.company.industry}")

    if conversation.company_id:
        research = ProspectResearch.objects.filter(company_id=conversation.company_id).first()
        if research is not None and research.summary:
            parts += ["", "VERIFIED RESEARCH", research.summary]
            if research.reason_observation:
                parts.append(f"Observation: {research.reason_observation}")

    parts += ["", "THE THREAD, OLDEST FIRST"]
    for entry in thread(conversation):
        who = "WE SENT" if entry.direction == "out" else "THEY REPLIED"
        if entry.direction == "in" and not entry.is_human:
            who = f"AUTOMATIC REPLY ({entry.auto_reply_kind})"
        when = entry.at.strftime("%d %b") if entry.at else "unknown date"
        parts.append(f"--- {who}, {when} ---")
        parts.append(f"Subject: {entry.subject}")
        parts.append(entry.text.strip())

    return "\n".join(part for part in parts if part is not None)


# --------------------------------------------------------------------------- #
# The agent
# --------------------------------------------------------------------------- #


@dataclass
class Briefed:
    brief: ConversationBrief | None = None
    draft_rejected: str = ""
    problems: list[str] = field(default_factory=list)
    job: Any = None

    @property
    def usable(self) -> bool:
        return self.brief is not None


def brief_conversation(*, conversation: Any, provider: Any = None, force: bool = False) -> Briefed:
    """Summarise a thread and draft a reply to it.

    Reuses the stored brief unless something new has arrived or ``force`` is
    set: a paid model call per page view would bill a customer for scrolling
    an inbox.

    Never raises. A model failure returns the reasons, because this is a
    screen somebody is waiting on and a thread is readable without a brief.
    """
    from apps.intelligence.research_agents import build_seller_context

    if (
        not force
        and conversation.ai_briefed_at
        and conversation.ai_brief_inbound_count == (conversation.inbound_count)
    ):
        return Briefed(brief=stored_brief(conversation))

    if conversation.inbound_count == 0:
        return Briefed(problems=["Nothing has been received in this thread yet."])

    source = build_context(conversation)
    seller = build_seller_context(organization=conversation.organization)

    try:
        result = run_prompt(
            organization=conversation.organization,
            prompt="conversation_brief",
            user_content=source,
            cacheable_context=seller,
            feature="conversation_brief",
            language_note=ai_language.reader_and_other_note(
                other_fields="`draft_reply`",
                other="the language of the latest message in the thread",
            ),
            subject=conversation,
            provider=provider,
        )
    except Exception as exc:
        logger.warning(
            "conversation_brief_failed",
            organization_id=str(conversation.organization.public_id),
            error=str(exc)[:200],
        )
        return Briefed(problems=[f"The brief could not be written: {str(exc)[:180]}"])

    brief = result.output
    # The figure check runs against the thread *and* what the seller says
    # about itself: a price in the seller's own description is theirs to
    # quote, while one the model remembered is not.
    verdict = verify_draft(brief, source=f"{source}\n{seller}")
    rejected = ""
    if not verdict.accepted:
        logger.info(
            "draft_reply_rejected",
            organization_id=str(conversation.organization.public_id),
            problems=verdict.problems[:3],
        )
        rejected = verdict.reason
        brief = brief.model_copy(update={"draft_reply": ""})

    store(conversation, brief, rejected=rejected, pin=result.job.prompt_pin)
    return Briefed(brief=brief, draft_rejected=rejected, job=result.job)


def store(
    conversation: Any, brief: ConversationBrief, *, rejected: str = "", pin: str = ""
) -> None:
    """Keep the brief on the conversation, with what it was written against."""
    conversation.ai_summary = brief.summary[:600]
    conversation.ai_what_they_want = brief.what_they_want[:300]
    conversation.ai_sentiment = brief.sentiment[:40]
    conversation.ai_next_action = brief.next_action
    conversation.ai_next_action_why = brief.why[:300]
    conversation.ai_draft_reply = brief.draft_reply
    conversation.ai_draft_rejected = rejected[:400]
    conversation.ai_commitments_avoided = list(brief.commitments_avoided)
    conversation.ai_unknowns = list(brief.unknowns)
    conversation.ai_confidence = str(brief.confidence)
    conversation.ai_prompt_pin = pin[:100]
    conversation.ai_briefed_at = timezone.now()
    conversation.ai_brief_inbound_count = conversation.inbound_count
    conversation.save(
        update_fields=[
            "ai_summary",
            "ai_what_they_want",
            "ai_sentiment",
            "ai_next_action",
            "ai_next_action_why",
            "ai_draft_reply",
            "ai_draft_rejected",
            "ai_commitments_avoided",
            "ai_unknowns",
            "ai_confidence",
            "ai_prompt_pin",
            "ai_briefed_at",
            "ai_brief_inbound_count",
            "updated_at",
        ]
    )


def stored_brief(conversation: Any) -> ConversationBrief | None:
    """The brief already on this conversation, if there is one."""
    if not conversation.ai_briefed_at:
        return None
    return ConversationBrief(
        summary=conversation.ai_summary,
        what_they_want=conversation.ai_what_they_want,
        sentiment=conversation.ai_sentiment,
        next_action=conversation.ai_next_action or NextAction.NEEDS_A_HUMAN,
        why=conversation.ai_next_action_why,
        draft_reply=conversation.ai_draft_reply,
        commitments_avoided=list(conversation.ai_commitments_avoided or []),
        unknowns=list(conversation.ai_unknowns or []),
        confidence=conversation.ai_confidence or "medium",
    )


def crm_stage(conversation: Any) -> dict[str, Any]:
    """Section 43's CRM stage, which 4.2 finally supplies.

    Until the pipeline existed this returned ``None`` and named the phase
    that would fill it, rather than inventing a stage from a lead status --
    section 44's nine stages are not ``LeadStatus``'s seven, and conflating
    them would have made the inbox disagree with the pipeline the moment one
    existed. That disagreement is now avoidable, so the real stage is read.

    **Not in the pipeline is a state, not a gap**, and the two must read
    differently: `in_pipeline` false means nobody has opened an opportunity
    with this person, which is a thing somebody can act on. The old `None`
    meant the feature did not exist.

    The lead's score comes back too. They answer different questions -- the
    score is what the product thinks of the prospect, the stage is what the
    salesperson has decided -- and section 8.9 wants the first labelled as a
    claim rather than merged into the second.
    """
    from apps.leads.models import Lead
    from apps.pipeline.board import stage_for_person

    lead = (
        Lead.all_objects.filter(
            organization_id=conversation.organization_id,
            person_id=conversation.person_id,
        )
        .order_by("-score")
        .first()
    )

    crm: dict[str, Any] = {
        "in_pipeline": False,
        "stage": None,
        "pipeline": None,
        "opportunity_id": None,
        "is_qualified": False,
        "owner": None,
    }
    if conversation.person_id is not None:
        crm = stage_for_person(organization=conversation.organization, person=conversation.person)

    return {
        **crm,
        # Kept for the clients written against 3.9, which read this key to
        # decide whether to show "not built yet". It now names the live
        # source instead of a phase number.
        "stage_source": "the CRM pipeline (section 44)",
        "lead_status": lead.status if lead is not None else None,
        "opportunity_score": lead.score if lead is not None else None,
        "score_band": (lead.score_breakdown or {}).get("band") if lead is not None else None,
        "score_confidence": (
            (lead.score_breakdown or {}).get("confidence") if lead is not None else None
        ),
    }


__all__ = [
    "FALSE_CLAIMS",
    "Briefed",
    "DraftVerdict",
    "ThreadEntry",
    "brief_conversation",
    "build_context",
    "crm_stage",
    "store",
    "stored_brief",
    "thread",
    "verify_draft",
]
