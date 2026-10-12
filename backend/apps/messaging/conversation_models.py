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
"""

from __future__ import annotations

from typing import Any

from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.common.models import TenantOwnedModel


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


__all__ = [
    "CERTAIN_STRATEGIES",
    "OPEN_STATES",
    "Conversation",
    "ConversationState",
    "InboundMessage",
    "MatchStrategy",
]
