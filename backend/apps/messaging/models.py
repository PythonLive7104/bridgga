"""Mailbox connections (PRD section 39).

A connected mailbox is the most dangerous row in the database and the most
valuable: it holds a credential that can read and send as a person, and
everything the product does with it is attributed to them by every recipient.

**Credentials are encrypted at rest and never returned by the API.** They go
in through ``set_secret`` and come out through ``get_secret``, both of which
are explicit calls rather than a transparent field -- see
``apps.common.encryption`` for why.

**Limits live on the mailbox, not on the campaign.** A mailbox can send so
much per day before its provider or its reputation objects, and that ceiling
is a property of the mailbox and its age. A campaign asking for more does not
make the mailbox able to deliver it; it just decides which messages do not go
today.

**Warmup is a ramp, not a flag.** A new mailbox that sends four hundred
messages on its first day is a new mailbox in a spam folder. The allowance
starts small and grows daily, and because it is computed from the start date
rather than stored, it cannot drift and no task has to tick it along.
"""

from __future__ import annotations

import secrets
from datetime import date, datetime, time, timedelta
from typing import Any

from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.common.encryption import decrypt, encrypt
from apps.common.models import TenantOwnedModel


class MailboxProvider(models.TextChoices):
    """The providers section 39 names."""

    SMTP = "smtp", _("SMTP")
    GMAIL = "gmail", _("Gmail")
    MICROSOFT = "microsoft", _("Microsoft 365")
    RESEND = "resend", _("Resend")
    SENDGRID = "sendgrid", _("SendGrid")
    MAILGUN = "mailgun", _("Mailgun")
    POSTMARK = "postmark", _("Postmark")
    SES = "ses", _("Amazon SES")


#: Providers reachable over SMTP with a username and a password or API key.
#: The distinction that matters is not the brand, it is whether connecting
#: needs an OAuth round trip.
SMTP_PROVIDERS = frozenset(
    {
        MailboxProvider.SMTP,
        MailboxProvider.RESEND,
        MailboxProvider.SENDGRID,
        MailboxProvider.MAILGUN,
        MailboxProvider.POSTMARK,
        MailboxProvider.SES,
    }
)

OAUTH_PROVIDERS = frozenset({MailboxProvider.GMAIL, MailboxProvider.MICROSOFT})

#: Host and port for the providers whose SMTP endpoint is fixed, so a
#: customer pasting an API key does not also have to look up a hostname.
SMTP_DEFAULTS: dict[str, tuple[str, int, str]] = {
    MailboxProvider.RESEND: ("smtp.resend.com", 587, "resend"),
    MailboxProvider.SENDGRID: ("smtp.sendgrid.net", 587, "apikey"),
    MailboxProvider.MAILGUN: ("smtp.mailgun.org", 587, ""),
    MailboxProvider.POSTMARK: ("smtp.postmarkapp.com", 587, ""),
    MailboxProvider.SES: ("email-smtp.us-east-1.amazonaws.com", 587, ""),
}


class MailboxStatus(models.TextChoices):
    PENDING = "pending", _("Not verified yet")
    CONNECTED = "connected", _("Connected")
    ERROR = "error", _("Not working")
    #: Paused by a human, or by the abuse thresholds in section 64.
    PAUSED = "paused", _("Paused")


#: Section 39's sending limits, as a default ramp. A mailbox starts at twenty
#: a day and grows by twenty a day to its ceiling -- conservative, which is
#: the only safe direction: too slow costs a week, too fast costs the domain.
WARMUP_START = 20
WARMUP_DAILY_INCREASE = 20
DEFAULT_DAILY_LIMIT = 200


class MailboxConnection(TenantOwnedModel):
    """One mailbox this customer can send from."""

    provider = models.CharField(
        _("provider"), max_length=16, choices=MailboxProvider.choices, default=MailboxProvider.SMTP
    )
    email_address = models.EmailField(_("address"), max_length=254)
    display_name = models.CharField(_("display name"), max_length=120, blank=True)
    reply_to = models.EmailField(_("reply-to"), max_length=254, blank=True)

    status = models.CharField(
        _("status"), max_length=12, choices=MailboxStatus.choices, default=MailboxStatus.PENDING
    )
    last_error = models.CharField(_("last error"), max_length=255, blank=True)
    verified_at = models.DateTimeField(_("verified at"), null=True, blank=True)

    # --- credentials ------------------------------------------------------
    host = models.CharField(_("SMTP host"), max_length=255, blank=True)
    port = models.PositiveSmallIntegerField(_("SMTP port"), default=587)
    use_tls = models.BooleanField(_("STARTTLS"), default=True)
    username = models.CharField(_("username"), max_length=255, blank=True)
    #: Encrypted. A password, an API key or an OAuth refresh token depending
    #: on the provider. Never serialised, never logged, never in a queryset
    #: that leaves this module.
    secret_encrypted = models.TextField(_("secret"), blank=True)
    oauth_expires_at = models.DateTimeField(_("token expires at"), null=True, blank=True)

    # --- limits (section 39) ---------------------------------------------
    daily_limit = models.PositiveIntegerField(_("daily limit"), default=DEFAULT_DAILY_LIMIT)
    hourly_limit = models.PositiveIntegerField(_("hourly limit"), default=30)
    #: Null means warmup is finished or was never needed -- an established
    #: mailbox moved across from another tool does not need to start at
    #: twenty a day.
    warmup_started_on = models.DateField(_("warmup started"), null=True, blank=True)

    #: Local sending hours. A message that lands at 03:00 reads as automated
    #: whatever it says, and section 36 asks for recipient-timezone awareness.
    send_window_start = models.TimeField(_("send from"), default=time(8, 0))
    send_window_end = models.TimeField(_("send until"), default=time(18, 0))
    #: 0 is Monday, matching ``date.weekday()``.
    send_days = models.JSONField(_("sending days"), default=list, blank=True)
    timezone_name = models.CharField(_("timezone"), max_length=64, default="UTC")

    # --- health (section 39: reputation monitoring) -----------------------
    sent_total = models.PositiveIntegerField(_("sent"), default=0)
    bounced_total = models.PositiveIntegerField(_("bounced"), default=0)
    complained_total = models.PositiveIntegerField(_("complaints"), default=0)
    last_sent_at = models.DateTimeField(_("last sent"), null=True, blank=True)

    # --- webhooks (section 39) -------------------------------------------
    #: Identifies this mailbox in its provider webhook URL.
    #:
    #: Per mailbox rather than per provider, and that is the whole design. A
    #: single ``/webhooks/resend`` endpoint would receive events for every
    #: customer on the platform and have to work out whose they were from the
    #: payload -- so an event for a message we never recorded could not be
    #: attributed at all, and the signing secret would have to be shared
    #: across tenants. A token in the path means the organization is known
    #: before the body is parsed, and the secret below is this customer's
    #: alone.
    webhook_token = models.CharField(
        _("webhook token"), max_length=64, unique=True, blank=True, db_index=True
    )
    #: The provider's signing secret, encrypted like the sending credential.
    #: Without it, events are refused rather than trusted -- see
    #: ``apps.messaging.webhooks``.
    webhook_secret_encrypted = models.TextField(_("webhook secret"), blank=True)
    last_event_at = models.DateTimeField(_("last event"), null=True, blank=True)

    # --- domain authentication -------------------------------------------
    domain_report = models.JSONField(_("domain report"), default=dict, blank=True)
    domain_checked_at = models.DateTimeField(_("domain checked at"), null=True, blank=True)

    class Meta:
        verbose_name = _("mailbox connection")
        verbose_name_plural = _("mailbox connections")
        ordering = ["email_address"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "email_address"],
                name="one_mailbox_per_address_per_org",
            )
        ]
        indexes = [
            models.Index(fields=["organization", "status"], name="mailbox_org_status_idx"),
        ]

    def __str__(self) -> str:
        return self.email_address

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self.webhook_token:
            # 32 bytes of urlsafe randomness. It appears in a URL that a
            # third party holds, so it is an identifier and not a secret --
            # the signature check is what authenticates an event.
            self.webhook_token = secrets.token_urlsafe(24)
        if not self.send_days:
            # Weekdays. A cold email on a Sunday is read on Monday at best.
            self.send_days = [0, 1, 2, 3, 4]
        super().save(*args, **kwargs)

    # --- credentials ------------------------------------------------------

    def set_secret(self, value: str) -> None:
        self.secret_encrypted = encrypt(value or "")

    def set_webhook_secret(self, value: str) -> None:
        self.webhook_secret_encrypted = encrypt(value or "")

    def get_webhook_secret(self) -> str:
        return decrypt(self.webhook_secret_encrypted)

    @property
    def has_webhook_secret(self) -> bool:
        return bool(self.webhook_secret_encrypted)

    def get_secret(self) -> str:
        """The decrypted credential. Every call site is a place to audit."""
        return decrypt(self.secret_encrypted)

    @property
    def has_secret(self) -> bool:
        return bool(self.secret_encrypted)

    @property
    def domain(self) -> str:
        return self.email_address.rsplit("@", 1)[-1].lower() if "@" in self.email_address else ""

    @property
    def from_header(self) -> str:
        return (
            f"{self.display_name} <{self.email_address}>"
            if self.display_name
            else self.email_address
        )

    # --- limits -----------------------------------------------------------

    def allowance_for(self, day: date | None = None) -> int:
        """How many messages this mailbox may send on a given day.

        Computed from the warmup start date rather than stored, so it cannot
        drift out of step with reality and no nightly task has to maintain
        it. A mailbox with no warmup date is already established and gets its
        full limit.
        """
        if self.status != MailboxStatus.CONNECTED:
            return 0
        if self.warmup_started_on is None:
            return self.daily_limit

        days_in = max((day or timezone.localdate()) - self.warmup_started_on, timedelta()).days
        ramped = WARMUP_START + WARMUP_DAILY_INCREASE * days_in
        return max(0, min(ramped, self.daily_limit))

    @property
    def is_warming_up(self) -> bool:
        return self.warmup_started_on is not None and self.allowance_for() < self.daily_limit

    def within_sending_window(self, at: datetime | None = None) -> bool:
        """Whether the mailbox's local clock is inside its sending hours."""
        import zoneinfo

        try:
            zone = zoneinfo.ZoneInfo(self.timezone_name or "UTC")
        except Exception:
            zone = zoneinfo.ZoneInfo("UTC")

        moment = (at or timezone.now()).astimezone(zone)
        if moment.weekday() not in (self.send_days or []):
            return False

        start, end = self.send_window_start, self.send_window_end
        if start <= end:
            return start <= moment.time() <= end
        # A window that wraps midnight, e.g. 22:00 to 06:00.
        return moment.time() >= start or moment.time() <= end

    # --- health -----------------------------------------------------------

    @property
    def bounce_rate(self) -> float:
        return (self.bounced_total / self.sent_total) if self.sent_total else 0.0

    @property
    def complaint_rate(self) -> float:
        return (self.complained_total / self.sent_total) if self.sent_total else 0.0

    @property
    def reputation_warning(self) -> str:
        """The thresholds mailbox providers actually act on.

        Gmail's published guidance for bulk senders is to stay under 0.3%
        complaints and never reach 0.5%. Bounce rates above a few per cent
        read as a bought list. Reported as words rather than a number because
        the number alone does not tell somebody to stop.
        """
        if self.sent_total < 50:
            return ""
        if self.complaint_rate >= 0.003:
            return _(
                "%(rate)s of recipients marked this as spam. "
                "Above 0.3%% mailbox providers begin filtering; pause and review "
                "the targeting before sending more."
            ) % {"rate": f"{self.complaint_rate:.1%}"}
        if self.bounce_rate >= 0.05:
            return _(
                "%(rate)s of messages bounced. Above 5%% suggests "
                "the list is unverified, and continuing damages the domain."
            ) % {"rate": f"{self.bounce_rate:.1%}"}
        return ""

    @property
    def domain_ready(self) -> bool:
        return bool(self.domain_report.get("ready_to_send"))


from apps.messaging.conversation_models import (  # noqa: E402
    Conversation,
    ConversationState,
    InboundMessage,
    MatchStrategy,
)
from apps.messaging.event_models import (  # noqa: E402
    BounceKind,
    EventType,
    MessageEvent,
)

__all__ = [
    "DEFAULT_DAILY_LIMIT",
    "OAUTH_PROVIDERS",
    "SMTP_DEFAULTS",
    "SMTP_PROVIDERS",
    "WARMUP_DAILY_INCREASE",
    "WARMUP_START",
    "BounceKind",
    "Conversation",
    "ConversationState",
    "EventType",
    "InboundMessage",
    "MailboxConnection",
    "MailboxProvider",
    "MailboxStatus",
    "MatchStrategy",
    "MessageEvent",
]
