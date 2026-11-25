"""Conversations and the replies that start them (PRD sections 42 and 43).

A conversation is the thread with one person: what we sent, what came back,
and whether anybody still owes a response. Section 43's unified inbox is a
view over these; section 42's classification is a judgement about the latest
reply in one.

**A conversation belongs to a person, not to a campaign.** Somebody emailed by
two campaigns and answering once has had one conversation with the business,
and showing it twice -- or attributing the answer to whichever campaign
happened to match first -- would misrepresent what happened. The campaign is
recorded on the conversation that started it and the thread outlives it.

**An auto-reply is stored and is not a reply.** An out-of-office is not a
human answering; treating it as one stops a sequence for somebody's holiday
and files a non-answer in the inbox as work to do. It is kept, because
"back on the 14th" is worth knowing and worth following up after, and
``is_human`` on ``InboundMessage`` is what separates the two everywhere else
in the product.

**Threading is a claim, not a fact.** Matching on ``In-Reply-To`` against an
id we generated is certain. Matching on a normalised subject and an address is
a guess that is usually right. The strategy that produced a match is recorded
on the conversation, so a wrong thread can be explained rather than merely
discovered.

**A label is a claim too.** Section 42's twelve categories are stored on the
reply with the model's reasoning, its confidence and the prompt version that
produced them, because a bare label is an assertion and section 8.9 requires
the evidence beside it. Nothing in the product acts on a label: it sorts an
inbox and it is shown to a person. What acts on a reply is in ``inbound``,
and it acts on facts -- a header that says the message is automatic, a
Message-ID that matches one we generated, an opt-out phrase in the text.
See ADR 0020 for why the one exception, the model's reading of an opt-out,
can only ever add a suppression and never remove one.
"""

from __future__ import annotations

from typing import Any

from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.ai.schemas import ReplyCategory
from apps.common.models import TenantOwnedModel

#: Section 42's twelve labels, as database choices.
#:
#: Derived from the schema the agent returns rather than retyped as a
#: ``TextChoices`` beside it. Two lists of the same twelve strings is two
#: lists that can disagree, and the way they disagree is that the model
#: returns a label the column will not store -- which fails at save time,
#: after the call was paid for.
#:
#: The labels are not translated here. They are an enum the API filters on
#: and the frontend owns the wording; a ``gettext`` label would put the
#: display string in two places as well.
REPLY_CATEGORY_CHOICES: list[tuple[str, str]] = [
    (label.value, label.value.replace("_", " ")) for label in ReplyCategory
]

#: Labels whose right next step is a person rather than a queue. Used by the
#: inbox to put a thread in front of somebody, and by nothing that sends.
NEEDS_A_HUMAN_LABELS = frozenset(
    {
        ReplyCategory.ANGRY.value,
        ReplyCategory.OBJECTION.value,
        ReplyCategory.MEETING_REQUEST.value,
        ReplyCategory.INTERESTED.value,
        ReplyCategory.QUESTION.value,
        ReplyCategory.REFERRAL.value,
    }
)

#: Labels that mean nobody needs to read this thread today. Deliberately
#: short: `not_interested` is **not** in it, because a decline is a sales
#: fact somebody may want to see and argue with, and `unclear` is not in it
#: either -- "we could not tell" is the one case where a human is the only
#: thing that can tell.
NO_ACTION_LABELS = frozenset(
    {
        ReplyCategory.OUT_OF_OFFICE.value,
        ReplyCategory.SPAM.value,
    }
)


class ConversationState(models.TextChoices):
    """Where a thread stands, from the point of view of who owes a message.

    Deliberately about obligation rather than sentiment: section 42 classifies
    *what a reply means* and that is a separate judgement with its own agent.
    This is the one a person scanning an inbox needs -- who is waiting on me.
    """

    #: We have sent and nobody has answered.
    AWAITING_REPLY = "awaiting_reply", _("Waiting for them")
    #: They answered and nobody has responded.
    NEEDS_RESPONSE = "needs_response", _("Needs a response")
    #: Somebody on our side answered their last message.
    RESPONDED = "responded", _("Responded")
    #: Closed deliberately -- not interested, wrong person, dealt with.
    CLOSED = "closed", _("Closed")


#: States that belong in the unified inbox's default view (section 43).
OPEN_STATES = frozenset({ConversationState.AWAITING_REPLY, ConversationState.NEEDS_RESPONSE})


class MatchStrategy(models.TextChoices):
    """How an inbound message was attached to a thread, by descending certainty.

    Recorded because the weaker strategies will occasionally be wrong, and a
    mis-threaded reply is far easier to explain when the product can say
    *why* it made the link (section 8.9).
    """

    #: ``In-Reply-To`` matched a Message-ID we generated. Exact.
    IN_REPLY_TO = "in_reply_to", _("Replied to a message we sent")
    #: Found further up the ``References`` chain. Still exact, one hop out.
    REFERENCES = "references", _("Referenced a message we sent")
    #: The sender's address matched a recent recipient, and the subject lines
    #: agree once prefixes are stripped. Usually right.
    SUBJECT_AND_SENDER = "subject_and_sender", _("Subject and sender matched")
    #: Only the address matched, against a message sent recently. A guess.
    SENDER_ONLY = "sender_only", _("Sender matched a recent message")
    #: Nothing matched. The message is kept and shown unattached.
    UNMATCHED = "unmatched", _("Not matched to anything")


#: Strategies that prove the link rather than infer it. Used where acting on
#: a wrong thread would cost something -- stopping a sequence, for instance.
CERTAIN_STRATEGIES = frozenset({MatchStrategy.IN_REPLY_TO, MatchStrategy.REFERENCES})


class Conversation(TenantOwnedModel):
    """One thread with one person."""

    person = models.ForeignKey(
        "contacts.Person",
        verbose_name=_("person"),
        on_delete=models.CASCADE,
        related_name="conversations",
    )
    company = models.ForeignKey(
        "companies.Company",
        verbose_name=_("company"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="conversations",
    )
    #: The campaign that started it, where one did. Nullable and not the
    #: owner: a thread that began with a campaign continues after it ends.
    campaign = models.ForeignKey(
        "campaigns.Campaign",
        verbose_name=_("campaign"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="conversations",
    )
    mailbox = models.ForeignKey(
        "messaging.MailboxConnection",
        verbose_name=_("mailbox"),
        on_delete=models.PROTECT,
        related_name="conversations",
    )

    subject = models.CharField(_("subject"), max_length=500, blank=True)
    state = models.CharField(
        _("state"),
        max_length=16,
        choices=ConversationState.choices,
        default=ConversationState.AWAITING_REPLY,
        db_index=True,
    )
    matched_by = models.CharField(
        _("matched by"), max_length=20, choices=MatchStrategy.choices, blank=True
    )

    #: Counted rather than inferred, so an inbox can sort on it.
    inbound_count = models.PositiveIntegerField(_("replies"), default=0)
    #: Human replies only. An out-of-office does not make a thread answered.
    human_inbound_count = models.PositiveIntegerField(_("human replies"), default=0)

    #: The label on the newest classified human reply (section 42).
    #:
    #: Denormalised, which the rest of this module avoids -- ``thread()``
    #: merges two queries rather than keeping a foreign key in step. The
    #: trade is different here: an inbox of a thousand threads filtered by
    #: label would need a correlated subquery per row to find each thread's
    #: newest reply, on the one screen in the product that is read all day.
    #:
    #: Safe to denormalise because it has exactly one writer. The classifier
    #: sets the reply's label and this field in the same transaction, so the
    #: two cannot drift, and nothing else may write it.
    latest_category = models.CharField(
        _("latest reply category"),
        max_length=20,
        choices=REPLY_CATEGORY_CHOICES,
        blank=True,
        db_index=True,
    )
    latest_category_at = models.DateTimeField(_("categorised at"), null=True, blank=True)

    first_sent_at = models.DateTimeField(_("first sent"), null=True, blank=True)
    last_inbound_at = models.DateTimeField(_("last reply"), null=True, blank=True)
    last_outbound_at = models.DateTimeField(_("last sent"), null=True, blank=True)
    closed_at = models.DateTimeField(_("closed at"), null=True, blank=True)

    owner = models.ForeignKey(
        "accounts.User",
        verbose_name=_("owner"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="conversations",
    )

    # --- the brief (section 43) ------------------------------------------
    #: Cached, because a paid model call per page view would bill a customer
    #: for scrolling an inbox. ``ai_brief_inbound_count`` records what the
    #: brief was written against, so it is reused until something new
    #: arrives rather than until a clock runs out.
    ai_summary = models.TextField(_("summary"), blank=True)
    ai_what_they_want = models.CharField(_("what they want"), max_length=300, blank=True)
    ai_sentiment = models.CharField(_("sentiment"), max_length=40, blank=True)
    ai_next_action = models.CharField(_("next action"), max_length=24, blank=True)
    ai_next_action_why = models.CharField(_("why"), max_length=300, blank=True)
    #: A draft for a person to read, edit and send themselves. **Nothing in
    #: this product sends it** -- section 8.4 keeps the human in the loop and
    #: section 41 puts autonomous replying behind a knowledge base, a policy
    #: and an audit trail, which is Phase 7.
    ai_draft_reply = models.TextField(_("draft reply"), blank=True)
    #: Why there is no draft, when a written one was refused. Shown, because
    #: "the agent tried to quote you a price" is worth knowing.
    ai_draft_rejected = models.CharField(_("draft refused"), max_length=400, blank=True)
    ai_commitments_avoided = models.JSONField(_("not promised"), default=list, blank=True)
    ai_unknowns = models.JSONField(_("unknowns"), default=list, blank=True)
    ai_confidence = models.CharField(_("confidence"), max_length=10, blank=True)
    ai_prompt_pin = models.CharField(_("prompt version"), max_length=100, blank=True)
    ai_briefed_at = models.DateTimeField(_("briefed at"), null=True, blank=True)
    ai_brief_inbound_count = models.PositiveIntegerField(_("replies when briefed"), default=0)

    class Meta:
        verbose_name = _("conversation")
        verbose_name_plural = _("conversations")
        ordering = ["-last_inbound_at", "-created_at"]
        constraints = [
            # One thread per person per mailbox. Not per campaign: somebody
            # emailed by two campaigns who answers once has had one
            # conversation with the business.
            models.UniqueConstraint(
                fields=["organization", "person", "mailbox"],
                name="one_conversation_per_person_per_mailbox",
            )
        ]
        indexes = [
            models.Index(
                fields=["organization", "state", "-last_inbound_at"],
                name="conversation_inbox_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.person}: {self.subject[:40]}"

    @property
    def is_open(self) -> bool:
        return self.state in OPEN_STATES

    @property
    def has_human_reply(self) -> bool:
        return self.human_inbound_count > 0

    @property
    def brief_is_current(self) -> bool:
        """Whether the stored brief still describes this thread."""
        return bool(self.ai_briefed_at) and (self.ai_brief_inbound_count == self.inbound_count)

    def close(self, *, at: Any = None) -> None:
        if self.state == ConversationState.CLOSED:
            return
        self.state = ConversationState.CLOSED
        self.closed_at = at or timezone.now()
        self.save(update_fields=["state", "closed_at", "updated_at"])


class InboundMessage(TenantOwnedModel):
    """One email that arrived."""

    conversation = models.ForeignKey(
        Conversation,
        verbose_name=_("conversation"),
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="inbound",
    )
    mailbox = models.ForeignKey(
        "messaging.MailboxConnection",
        verbose_name=_("mailbox"),
        on_delete=models.CASCADE,
        related_name="inbound",
    )
    person = models.ForeignKey(
        "contacts.Person",
        verbose_name=_("person"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inbound_messages",
    )
    #: The message this answers, where threading was exact.
    replying_to = models.ForeignKey(
        "campaigns.Message",
        verbose_name=_("replying to"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="replies",
    )

    #: The sender's own Message-ID. The idempotency key: a mailbox re-synced
    #: from IMAP hands over the same message again, and a webhook can be
    #: retried.
    rfc_message_id = models.CharField(_("Message-ID"), max_length=255, db_index=True)
    in_reply_to = models.CharField(_("In-Reply-To"), max_length=255, blank=True)
    references = models.TextField(_("References"), blank=True)

    from_address = models.EmailField(_("from"), max_length=254, db_index=True)
    from_name = models.CharField(_("from name"), max_length=200, blank=True)
    to_address = models.EmailField(_("to"), max_length=254, blank=True)
    subject = models.CharField(_("subject"), max_length=500, blank=True)

    #: The whole body as received.
    body = models.TextField(_("body"), blank=True)
    #: The body with quoted history and signature removed -- what this person
    #: actually wrote this time. Everything that reads a reply reads this:
    #: a keyword check against the full body would match our own unsubscribe
    #: footer quoted back at us, and suppress somebody for answering "sure,
    #: let us talk".
    new_text = models.TextField(_("new text"), blank=True)

    #: Whether a person wrote it. An out-of-office is stored and is not a
    #: reply -- see the module docstring.
    is_human = models.BooleanField(_("written by a person"), default=True)
    auto_reply_kind = models.CharField(_("automatic reply"), max_length=24, blank=True)
    #: Set when the new text contains an unmistakable opt-out. Section 63
    #: honours a request to be left alone however it is expressed, and some
    #: people reply "remove me" rather than clicking a link.
    opt_out_detected = models.BooleanField(_("asked to be removed"), default=False)

    matched_by = models.CharField(
        _("matched by"),
        max_length=20,
        choices=MatchStrategy.choices,
        default=MatchStrategy.UNMATCHED,
    )
    source = models.CharField(_("source"), max_length=16, blank=True)

    # --- what the reply means (section 42) --------------------------------
    #: One of the twelve labels, or blank until the classifier has run.
    #:
    #: Blank and ``classified_at`` null are two different facts and both are
    #: kept: blank with a null timestamp means nobody has looked yet, blank
    #: with a timestamp means the attempt failed. A single field would make
    #: "we have not asked" and "we asked and could not tell" the same value,
    #: and the inbox needs to say which (section 8.9).
    category = models.CharField(
        _("category"),
        max_length=20,
        choices=REPLY_CATEGORY_CHOICES,
        blank=True,
        db_index=True,
    )
    category_confidence = models.CharField(_("confidence"), max_length=10, blank=True)
    #: Why the model chose it. Shown next to the label, because a label on
    #: its own is an assertion and section 8.9 wants the reasoning with it.
    category_reasoning = models.CharField(_("reasoning"), max_length=500, blank=True)
    category_next_step = models.CharField(_("suggested next step"), max_length=300, blank=True)
    #: The model's own reading of whether this is a request to stop. Kept
    #: apart from ``opt_out_detected``, which is the deterministic one: the
    #: two disagree in both directions and which one found it decides what
    #: can be said about the suppression afterwards. See ADR 0020.
    category_opt_out = models.BooleanField(_("model read an opt-out"), default=False)
    #: The pinned prompt and guardrails version, e.g. ``reply_classification@2g2``.
    #: Without it a label cannot be attributed to the prompt that produced it,
    #: and a stored label outlives several prompt versions.
    category_prompt_pin = models.CharField(_("prompt version"), max_length=100, blank=True)
    classified_at = models.DateTimeField(_("classified at"), null=True, blank=True)
    #: Why there is no label. Kept so a thread can say "the classifier could
    #: not reach the model" rather than showing an empty space.
    classification_error = models.CharField(_("classification error"), max_length=255, blank=True)
    received_at = models.DateTimeField(_("received at"), db_index=True)
    synced_at = models.DateTimeField(_("synced at"), auto_now_add=True)
    raw_headers = models.JSONField(_("headers"), default=dict, blank=True)

    class Meta:
        verbose_name = _("inbound message")
        verbose_name_plural = _("inbound messages")
        ordering = ["-received_at"]
        constraints = [
            # One row per message per mailbox. A re-sync from IMAP offers the
            # same message again and a webhook can be retried; without this,
            # one reply would stop a sequence, then stop it again, and the
            # inbox would show a thread answered twice.
            models.UniqueConstraint(
                fields=["mailbox", "rfc_message_id"],
                name="one_inbound_per_message_per_mailbox",
            )
        ]
        indexes = [
            models.Index(fields=["organization", "-received_at"], name="inbound_org_recent_idx"),
            models.Index(fields=["conversation", "received_at"], name="inbound_thread_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.from_address}: {self.subject[:40]}"

    @property
    def is_reply(self) -> bool:
        """Whether this counts as somebody answering.

        A machine-generated message never does, whatever it says.
        """
        return self.is_human

    @property
    def matched_with_certainty(self) -> bool:
        return self.matched_by in CERTAIN_STRATEGIES

    @property
    def is_classified(self) -> bool:
        return bool(self.category)

    @property
    def classification_attempted(self) -> bool:
        """Whether anybody has tried, successfully or not.

        The pair of this and ``is_classified`` is what lets a screen say
        "not classified yet" and "could not be classified" differently. One
        is a queue that has not drained; the other is a failure with a
        reason, and telling a customer the first when it is the second is
        how a stuck queue goes unnoticed for a week.
        """
        return self.classified_at is not None

    @property
    def needs_a_human(self) -> bool:
        """Whether the label says a person should read this thread.

        Advisory, and read by the inbox only. Nothing in the product acts on
        it: a label is a judgement about a sentence, and ADR 0019's rule is
        that a machine may slow a customer down and not end anything.
        """
        return self.category in NEEDS_A_HUMAN_LABELS


__all__ = [
    "CERTAIN_STRATEGIES",
    "NEEDS_A_HUMAN_LABELS",
    "NO_ACTION_LABELS",
    "OPEN_STATES",
    "REPLY_CATEGORY_CHOICES",
    "Conversation",
    "ConversationState",
    "InboundMessage",
    "MatchStrategy",
    "ReplyCategory",
]
