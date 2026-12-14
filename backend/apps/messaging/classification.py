"""The reply classification agent (PRD section 42).

Twelve labels for one arrived reply, stored on it with the reasoning, the
confidence and the prompt version that produced them.

## A label sorts an inbox. It does not decide anything

Everything that happens to a reply already happened before this ran, and it
happened on facts: ``inbound.apply_effects`` honours an opt-out found by a
regex in the text, stops a sequence when a *human* reply matched a Message-ID
we generated, and moves the lead to engaged. None of it waits for a model.

That ordering is deliberate and it is the opposite of how this feature is
usually built. The reasons:

* **The model is on the wrong side of a webhook.** A provider posts a reply
  and expects a 200 inside a few seconds. A paid model call inside that
  handler turns somebody else's rate limit into our lost replies, and the
  retry re-charges it.
* **A label is a judgement about a sentence.** "No budget this quarter" is
  an `objection` or a `not_interested` depending on a reading, and the two
  readings differ about whether a prospect is finished. ADR 0019's rule is
  that a machine may slow a customer down and not end anything -- so the
  label is shown to a person who decides, rather than retiring the lead.
* **A sequence already stopped.** Any human reply stops it. A classifier
  that stopped it again would add nothing, and one that *resumed* it on
  reading `out_of_office` would restart a sequence on a model's opinion.

So this module writes fields and sends one signal: it can add a suppression.

## The one thing it may do: add a suppression, never remove one

Section 63 honours a request to be left alone however it is phrased, and the
deterministic detector is deliberately conservative -- ``test_replies`` has a
standing xfail for "how does your unsubscribe handling work for our own
campaigns?", because a bare mention of the word is indistinguishable from a
request to a regular expression. A model reads that correctly.

So when the model flags an opt-out the regex missed, the address is
suppressed, recorded with the model's reasoning as evidence and the source
named as the classifier so it is never mistaken for a click.

The asymmetry is the whole design. A model that misses a request costs a
compliance breach; a model that invents one costs one prospect. There is no
path in this module that lifts a suppression, and ``suppress`` keeps the
earliest date and the original reason when an entry already exists, so a
later model opinion cannot soften what somebody actually asked for.

## Cost

Cheap tier, one call per human reply, roughly 300 input tokens. Automatic
replies are not classified at all: an out-of-office has a header saying so,
``detect_machine`` already read it, and paying a model to agree is paying for
a fact we have. ``auto_reply_kind`` is mapped straight to `out_of_office`
instead, with the confidence recorded as high and no model call made.

Re-classification is explicit. A stored label is never overwritten unless
``force`` is passed, because the body of a reply does not change and a second
call would bill a customer for the same sentence twice.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import structlog
from django.db import transaction
from django.utils import timezone

from apps.ai.runner import run_prompt
from apps.ai.schemas import ReplyCategory, ReplyClassification
from apps.messaging import parsing

logger = structlog.get_logger(__name__)

#: Longest slice of a reply the classifier is shown. A label turns on the
#: first few sentences; a forwarded forty-message thread costs tokens and
#: buries them. The new text is already quote-stripped, so this only bites on
#: somebody genuinely writing an essay.
MAX_TEXT = 4_000

#: Nothing to classify. One character cannot say anything -- "?" is the real
#: example -- and `unclear` is the answer without a model call.
#:
#: Deliberately not two. "no" is two characters and is a decline, which is
#: `not_interested` and a different next action from "we could not tell". The
#: saving from shortcutting two-character replies is not worth mislabelling
#: the shortest real answer there is.
MIN_TEXT = 1


@dataclass
class Classified:
    """What the classifier concluded, and how it got there."""

    classification: ReplyClassification | None = None
    #: How the label was reached: ``model``, ``auto_reply`` or ``empty``.
    #: Recorded because two of the three are free and one is not, and a cost
    #: question about this feature is unanswerable without it.
    decided_by: str = ""
    #: An address suppressed because the model read an opt-out the
    #: deterministic detector missed. One entry at most.
    suppressed: str = ""
    problems: list[str] = field(default_factory=list)
    job: Any = None

    @property
    def usable(self) -> bool:
        return self.classification is not None

    @property
    def category(self) -> str:
        return self.classification.category if self.classification else ""


def _shortcut(row: Any) -> ReplyClassification | None:
    """The answer, where it is already known without spending anything.

    Two cases, and both are facts rather than guesses:

    * **An automatic reply.** ``detect_machine`` read the headers --
      ``Auto-Submitted``, ``X-Autoreply``, a precedence of bulk. The label
      follows from the header, and the prompt's own rule agrees: an absence
      reply is `out_of_office` whatever else it says. Paying a model to
      restate a header is paying for a fact we have, on the highest-volume
      message type in the product.
    * **Nothing written.** A reply whose new text is empty or a character
      long says nothing, and `unclear` is the honest label. Confidence is
      recorded as high, because "this is unclear" is something we are sure
      of.
    """
    if not row.is_human:
        kind = (row.auto_reply_kind or "an automatic reply").replace("_", " ")
        return ReplyClassification(
            category=ReplyCategory.OUT_OF_OFFICE,
            confidence="high",
            reasoning=f"The mail headers mark this as {kind}; no model call was made.",
            # Read from the deterministic detector, which has already run and
            # is authoritative. A machine message can still carry a genuine
            # opt-out -- some list software answers with one.
            contains_opt_out=bool(row.opt_out_detected),
            suggested_next_step="Try again after they are back.",
        )

    if len((row.new_text or "").strip()) <= MIN_TEXT:
        return ReplyClassification(
            category=ReplyCategory.UNCLEAR,
            confidence="high",
            reasoning="The reply contains no text of its own once quoted history is removed.",
            contains_opt_out=bool(row.opt_out_detected),
            suggested_next_step="Read the thread; there is nothing here to go on.",
        )

    return None


def classify_reply(*, row: Any, provider: Any = None, force: bool = False) -> Classified:
    """Label one arrived reply, and store the label on it.

    Never raises. A model failure is recorded on the row with its reason and
    returned in ``problems``: a thread is readable without a label, and a
    classifier that could take down reply ingestion would be worse than one
    that is sometimes missing.
    """
    if row.category and not force:
        # The body of a reply does not change. A second call would bill a
        # customer for the same sentence twice.
        return Classified(classification=stored_classification(row), decided_by="stored")

    shortcut = _shortcut(row)
    if shortcut is not None:
        _store(row, shortcut, pin="")
        return Classified(
            classification=shortcut,
            decided_by="auto_reply" if not row.is_human else "empty",
        )

    # The new text, never the body. Every reply contains our own message
    # quoted back, footer included, and ours says "to stop receiving these":
    # a classifier shown the body reads our unsubscribe link back to us as
    # the sender's request. There is deliberately no fallback to `body` --
    # an empty new text is already answered by `_shortcut` above, and a
    # fallback here would be a quiet way for the quoted history to reach the
    # prompt if that ever changed.
    text = (row.new_text or "").strip()[:MAX_TEXT]

    try:
        result = run_prompt(
            organization=row.organization,
            prompt="reply_classification",
            user_content=text,
            feature="reply_classification",
            subject=row,
            provider=provider,
        )
    except Exception as exc:
        reason = f"{type(exc).__name__}: {exc}"
        logger.warning(
            "reply_classification_failed",
            organization_id=str(row.organization.public_id),
            inbound_id=str(row.public_id),
            error=reason[:200],
        )
        # The timestamp is set even though nothing was decided, so the row
        # reads as "we tried and could not" rather than "nobody has looked".
        row.classification_error = reason[:255]
        row.classified_at = timezone.now()
        row.save(update_fields=["classification_error", "classified_at", "updated_at"])
        return Classified(problems=[f"The reply could not be classified: {reason[:180]}"])

    classification = result.output
    _store(row, classification, pin=result.job.prompt_pin)

    outcome = Classified(
        classification=classification,
        decided_by="model",
        job=result.job,
    )
    outcome.suppressed = _honour_opt_out(row, classification)
    return outcome


def _honour_opt_out(row: Any, classification: ReplyClassification) -> str:
    """Suppress the sender when the model read a request the regex missed.

    One direction only. There is no branch here that lifts a suppression,
    and there must never be one: the deterministic detector and the model
    disagree in both directions, and the only safe resolution is that either
    finding it is enough.

    Returns the address suppressed, or "" when nothing needed doing --
    including when ``apply_effects`` already suppressed it, which is the
    common case and is left alone so the earlier record keeps its own
    source and date.
    """
    from apps.compliance import services as compliance

    if not classification.contains_opt_out:
        return ""
    if row.opt_out_detected:
        # Already suppressed by ``apply_effects``, with the quote as
        # evidence. Re-recording it would add nothing and the service keeps
        # the first date anyway.
        return ""
    if not row.from_address:
        return ""

    compliance.suppress(
        organization=row.organization,
        address=row.from_address,
        reason="unsubscribed",
        # Named so it is never mistaken for a click or a header. Somebody
        # auditing a suppression needs to know a model read it.
        source="reply classifier",
        person=row.person,
        evidence={
            "message_id": row.rfc_message_id,
            "received_at": row.received_at.isoformat(),
            "quote": parsing.first_paragraph(row.new_text)[:400],
            "found_by": "reply_classification agent",
            "category": str(classification.category),
            "model_reasoning": classification.reasoning[:400],
            "prompt": row.category_prompt_pin,
        },
        suppressed_at=row.received_at,
        notes="The deterministic opt-out detector did not match this wording.",
    )
    logger.info(
        "opt_out_found_by_classifier",
        organization_id=str(row.organization.public_id),
        inbound_id=str(row.public_id),
        category=str(classification.category),
    )
    return row.from_address


def _store(row: Any, classification: ReplyClassification, *, pin: str) -> None:
    """Write the label onto the reply and onto its thread, together.

    One transaction and one writer, which is what makes
    ``Conversation.latest_category`` safe to denormalise.
    """
    now = timezone.now()

    with transaction.atomic():
        row.category = str(classification.category)
        row.category_confidence = str(classification.confidence)[:10]
        row.category_reasoning = classification.reasoning[:500]
        row.category_next_step = classification.suggested_next_step[:300]
        row.category_opt_out = bool(classification.contains_opt_out)
        row.category_prompt_pin = pin[:100]
        row.classified_at = now
        row.classification_error = ""
        row.save(
            update_fields=[
                "category",
                "category_confidence",
                "category_reasoning",
                "category_next_step",
                "category_opt_out",
                "category_prompt_pin",
                "classified_at",
                "classification_error",
                "updated_at",
            ]
        )
        _touch_conversation(row)
    _announce(row)


#: Replies nobody needs a bell for: an auto-responder and junk.
_QUIET = {"out_of_office", "spam", "unclear"}
_HOT = {"interested", "meeting_request"}


def _announce(row: Any) -> None:
    """Tell the team about a reply. Never allowed to fail the classification.

    Only the first classification of a reply announces: ``dedupe_key`` is the
    reply itself, so a re-run of the classifier (a changed prompt, a retry)
    does not ring the bell a second time.
    """
    from apps.notifications.models import Kind
    from apps.notifications.service import notify

    category = row.category
    if category in _QUIET:
        return
    hot = category in _HOT
    who = row.from_address or ""
    notify(
        organization=row.organization,
        kind=Kind.HOT_LEAD if hot else Kind.REPLY,
        code="reply.interested" if hot else "reply.replied",
        params={
            "who": who,
            "body": (row.category_next_step or parsing.first_paragraph(row.new_text))[:300],
        },
        link="/inbox",
        dedupe_key=f"reply:{row.public_id}",
    )


def _touch_conversation(row: Any) -> None:
    """Keep ``latest_category`` pointing at the newest classified reply.

    Guarded on the arrival time rather than assuming this reply is the
    newest one. Classification runs out of band, so a batch of three replies
    can finish in any order, and the last task to run is not the last reply
    to arrive -- without the guard, a thread would show the label of
    whichever call the queue happened to finish last.
    """
    conversation = row.conversation
    if conversation is None:
        return

    at = row.received_at
    if conversation.latest_category and conversation.latest_category_at:
        if conversation.latest_category_at > at:
            return

    conversation.latest_category = row.category
    conversation.latest_category_at = at
    conversation.save(update_fields=["latest_category", "latest_category_at", "updated_at"])


def stored_classification(row: Any) -> ReplyClassification | None:
    """The label already on this reply, if there is one."""
    if not row.category:
        return None
    return ReplyClassification(
        category=row.category,
        confidence=row.category_confidence or "medium",
        reasoning=row.category_reasoning,
        contains_opt_out=row.category_opt_out,
        suggested_next_step=row.category_next_step,
    )


def classify_pending(
    *,
    organization: Any = None,
    limit: int = 100,
    retry_failed: bool = False,
) -> dict[str, int]:
    """Classify replies nobody has looked at yet.

    The batch path, used by the task that runs after a mailbox sync and by
    hand after a backfill. Ordered oldest first so a backlog drains in the
    order it arrived, and bounded by ``limit`` because the only thing worse
    than an unclassified inbox is an unbounded bill.

    Only human replies cost anything; an automatic one is labelled from its
    headers for free, which is why they are included here rather than
    filtered out.

    **``retry_failed`` is off by default and that is a cost decision, not an
    oversight.** A row whose attempt failed has ``classified_at`` set and no
    category, and the default query skips it: a reply the provider refuses
    will go on being refused, and a sweep that retried every failure on every
    pass would spend money in a loop for ever. The three ways a failure gets
    another chance are the task's own two retries, this flag when an operator
    knows an outage has ended, and the per-thread endpoint, which re-runs
    anything unlabelled because somebody is looking at that thread and asked.
    """
    from apps.messaging.conversation_models import InboundMessage

    rows = InboundMessage.all_objects.filter(category="")
    if not retry_failed:
        rows = rows.filter(classified_at__isnull=True)
    if organization is not None:
        rows = rows.filter(organization=organization)

    totals = {"classified": 0, "failed": 0, "free": 0, "suppressed": 0}

    for row in rows.select_related("organization", "conversation", "person").order_by(
        "received_at"
    )[:limit]:
        outcome = classify_reply(row=row)
        if not outcome.usable:
            totals["failed"] += 1
            continue
        totals["classified"] += 1
        if outcome.decided_by != "model":
            totals["free"] += 1
        if outcome.suppressed:
            totals["suppressed"] += 1

    return totals


__all__ = [
    "MAX_TEXT",
    "MIN_TEXT",
    "Classified",
    "classify_pending",
    "classify_reply",
    "stored_classification",
]
