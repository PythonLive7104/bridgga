"""What happened to a message after it left (PRD sections 39, 47 and 64).

Until now ``MailboxConnection.bounced_total`` and ``complained_total`` were
columns nothing wrote to, so ``reputation_warning`` was arithmetic over
zeroes. This is where they become real, and where a complaint becomes a
suppression rather than a number.

**Idempotency is the property everything else rests on.** Every provider
retries a webhook it did not get a 2xx for, and several deliver the same event
twice under normal operation. Double-counting a bounce inflates a reputation
figure that decides whether sending pauses; double-counting a complaint is
worse, because the rate is compared against a threshold of 0.3%. So the
uniqueness is a database constraint on the provider's own event id, and where
a provider does not send one, on a fingerprint computed from the event's
content. A replayed event collides; it does not accumulate.

**An event may arrive for a message we never recorded.** A test send from the
provider's dashboard, a message from before this platform, a bounce for an
address somebody emailed by hand. ``message`` is nullable for that reason, and
the event is still stored and still acted on: a hard bounce is a fact about an
address whether or not we sent the message that found it out.

**Opens are recorded and never treated as an outcome.** Apple Mail
Privacy Protection pre-fetches images, so a recorded open may mean a machine
in a data centre looked at a pixel. Section 8.8 allows opens as a diagnostic
and forbids them as a headline, and ``OUTCOME_EVENTS`` below is what keeps
that distinction in code rather than in a docstring.
"""

from __future__ import annotations

import hashlib
from typing import Any

from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.common.models import TenantOwnedModel


class EventType(models.TextChoices):
    """One vocabulary, whatever the provider called it.

    Each provider has its own words -- SendGrid's ``dropped``, Mailgun's
    ``failed`` with a severity, SES's ``Bounce`` with a ``bounceType``. They
    are mapped onto this list on the way in, so nothing downstream has to
    know which provider sent an event.
    """

    #: The provider accepted it. Not the same as read by a human.
    DELIVERED = "delivered", _("Delivered")
    #: Permanently undeliverable. The address is dead.
    BOUNCED = "bounced", _("Bounced")
    #: Temporarily undeliverable -- a full mailbox, a greylist, a timeout.
    DEFERRED = "deferred", _("Deferred")
    #: Marked as spam by the recipient. The one event with legal weight.
    COMPLAINED = "complained", _("Marked as spam")
    #: The provider refused to attempt it, usually its own suppression list.
    DROPPED = "dropped", _("Not attempted")
    #: Diagnostic only. See the module docstring.
    OPENED = "opened", _("Opened")
    CLICKED = "clicked", _("Clicked")
    #: An opt-out collected by the provider rather than by our own link.
    UNSUBSCRIBED = "unsubscribed", _("Unsubscribed")


class BounceKind(models.TextChoices):
    """Whether a bounce is a fact about the address or about today.

    The distinction decides whether somebody is suppressed forever. A hard
    bounce means the address does not exist; a soft bounce means a mailbox was
    full on Tuesday, and suppressing for that would lose a real prospect to a
    temporary condition.
    """

    HARD = "hard", _("Permanent")
    SOFT = "soft", _("Temporary")
    #: The recipient's server refused us rather than the address being bad --
    #: a reputation block. Not the person's fault and not permanent, but it
    #: must not be retried blindly either.
    BLOCKED = "blocked", _("Blocked by the receiving server")
    UNKNOWN = "unknown", _("Unclear")


#: Events that change what the product may do: counted against reputation, or
#: acted on by suppressing somebody.
CONSEQUENTIAL_EVENTS = frozenset(
    {EventType.BOUNCED, EventType.COMPLAINED, EventType.UNSUBSCRIBED}
)

#: Events that count toward a mailbox's reputation figures (section 39).
#: ``DEFERRED`` is excluded: a greylisted message usually arrives on the
#: retry, and counting it as a bounce would make a healthy mailbox look
#: broken.
REPUTATION_EVENTS = frozenset({EventType.BOUNCED, EventType.COMPLAINED})

#: Events that may be reported as an outcome (section 8.8). Deliberately
#: empty of opens and clicks: a pre-fetched tracking pixel is not a person
#: reading an email, and a dashboard that ranks campaigns by open rate is
#: ranking them by how many recipients use Apple Mail.
OUTCOME_EVENTS = frozenset({EventType.COMPLAINED, EventType.UNSUBSCRIBED})


def fingerprint(
    *,
    provider: str,
    event_type: str,
    recipient: str,
    occurred_at: Any,
    provider_message_id: str = "",
) -> str:
    """A stable id for an event whose provider did not give it one.

    Postmark and some SES notifications carry no event identifier, so without
    this a retry would be indistinguishable from a second bounce. Built from
    the parts that make an event *that* event: anything more (a received
    timestamp, a payload hash) would differ between two deliveries of the
    same thing and defeat the point.
    """
    stamp = occurred_at.isoformat() if hasattr(occurred_at, "isoformat") else str(occurred_at)
    raw = "|".join(
        [
            (provider or "").lower(),
            (event_type or "").lower(),
            (recipient or "").strip().lower(),
            stamp,
            provider_message_id or "",
        ]
    )
    return hashlib.sha256(raw.encode()).hexdigest()


class MessageEvent(TenantOwnedModel):
    """One thing a provider told us about one message."""

    #: Null when the event is for a message this platform never recorded.
    #: See the module docstring -- the event is still stored and still acted
    #: on, because a hard bounce is a fact about an address either way.
    message = models.ForeignKey(
        "campaigns.Message",
        verbose_name=_("message"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="events",
    )
    mailbox = models.ForeignKey(
        "messaging.MailboxConnection",
        verbose_name=_("mailbox"),
        on_delete=models.CASCADE,
        related_name="events",
    )
    person = models.ForeignKey(
        "contacts.Person",
        verbose_name=_("person"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="message_events",
    )

    event_type = models.CharField(
        _("event"), max_length=14, choices=EventType.choices, db_index=True
    )
    bounce_kind = models.CharField(
        _("bounce kind"),
        max_length=8,
        choices=BounceKind.choices,
        blank=True,
    )

    provider = models.CharField(_("provider"), max_length=16, db_index=True)
    #: The provider's own id where it sends one, otherwise ``fingerprint()``.
    #: The uniqueness below is what makes a retry harmless.
    provider_event_id = models.CharField(_("provider event id"), max_length=200)
    provider_message_id = models.CharField(
        _("provider message id"), max_length=255, blank=True, db_index=True
    )

    recipient = models.EmailField(_("recipient"), max_length=254, db_index=True)
    #: When it happened, per the provider.
    occurred_at = models.DateTimeField(_("occurred at"), db_index=True)
    #: When we heard about it. Different from the above by minutes or hours,
    #: and the gap is worth keeping: a reputation figure that moved yesterday
    #: and reached us today was still true yesterday.
    received_at = models.DateTimeField(_("received at"), auto_now_add=True)

    #: The provider's own words -- an SMTP response, a bounce description.
    #: Shown to the customer, because "550 mailbox unavailable" is more use
    #: than "bounced".
    detail = models.CharField(_("detail"), max_length=500, blank=True)
    #: The payload as received. Kept for the cases the normaliser got wrong,
    #: which is how every provider integration eventually gets fixed.
    raw = models.JSONField(_("payload"), default=dict, blank=True)

    #: Set once the event's consequences have been applied, so a replay
    #: cannot suppress somebody twice or move a counter again.
    applied_at = models.DateTimeField(_("applied at"), null=True, blank=True)

    class Meta:
        verbose_name = _("message event")
        verbose_name_plural = _("message events")
        ordering = ["-occurred_at"]
        constraints = [
            # The idempotency guarantee. Scoped to the provider rather than
            # to the organization: a provider's event ids are unique within
            # its own account, and scoping by organization would let a
            # forged event for another tenant insert alongside the real one.
            models.UniqueConstraint(
                fields=["provider", "provider_event_id"],
                name="one_row_per_provider_event",
            )
        ]
        indexes = [
            models.Index(
                fields=["mailbox", "event_type", "occurred_at"],
                name="event_mailbox_type_idx",
            ),
            models.Index(
                fields=["organization", "recipient"], name="event_org_recipient_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_event_type_display()}: {self.recipient}"

    @property
    def is_consequential(self) -> bool:
        return self.event_type in CONSEQUENTIAL_EVENTS

    @property
    def counts_against_reputation(self) -> bool:
        return self.event_type in REPUTATION_EVENTS

    @property
    def suppresses(self) -> bool:
        """Whether this event means stop contacting the address.

        A complaint always does: somebody pressed the spam button, which
        section 63 treats as an opt-out however it was expressed. A bounce
        does only when it is permanent -- a full mailbox on Tuesday is not a
        reason to lose a prospect forever.
        """
        if self.event_type in {EventType.COMPLAINED, EventType.UNSUBSCRIBED}:
            return True
        return self.event_type == EventType.BOUNCED and self.bounce_kind == BounceKind.HARD


__all__ = [
    "CONSEQUENTIAL_EVENTS",
    "OUTCOME_EVENTS",
    "REPUTATION_EVENTS",
    "BounceKind",
    "EventType",
    "MessageEvent",
    "fingerprint",
]
