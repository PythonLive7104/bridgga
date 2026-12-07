"""Billing foundation (PRD sections 67 to 69).

Phase 1 ships the shape only: plans, subscriptions, a credit ledger and a usage
record. No checkout, no provider calls -- those arrive in Phase 4 once there is
something worth charging for.

Two decisions here are hard to change later, so they are made now:

* Money is stored as integer minor units (kobo, cents) plus a currency code.
  Floats lose money, and a single column cannot represent NGN and USD at once.
* Credits are an append-only ledger, not a mutable balance column. A balance
  that can be overwritten cannot be reconciled when a customer disputes it, and
  concurrent AI jobs would race on it.
"""

from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.utils.translation import gettext_lazy as _

from apps.common.models import BaseModel, TenantOwnedModel


class PlanTier(models.TextChoices):
    FREE = "free", _("Free")
    STARTER = "starter", _("Starter")
    GROWTH = "growth", _("Growth")
    AGENCY = "agency", _("Agency")
    ENTERPRISE = "enterprise", _("Enterprise")


class PaymentProvider(models.TextChoices):
    # African payment rails first (PRD section 67).
    BACHS = "bachs", _("Bachs")
    PAYSTACK = "paystack", _("Paystack")
    FLUTTERWAVE = "flutterwave", _("Flutterwave")
    STRIPE = "stripe", _("Stripe")
    MANUAL = "manual", _("Manual / invoice")


class Plan(BaseModel):
    """A purchasable plan. Platform-wide, not tenant-owned."""

    tier = models.CharField(_("tier"), max_length=32, choices=PlanTier.choices, unique=True)
    name = models.CharField(_("name"), max_length=100)
    description = models.TextField(_("description"), blank=True)

    monthly_price_minor = models.BigIntegerField(_("monthly price (minor units)"), default=0)
    currency = models.CharField(_("currency"), max_length=3, default="USD")

    # Quotas. Null means unlimited, which is different from zero.
    included_credits = models.IntegerField(_("included monthly credits"), default=0)
    max_seats = models.IntegerField(_("max seats"), null=True, blank=True)
    max_workspaces = models.IntegerField(_("max workspaces"), null=True, blank=True)
    #: Websites (company profiles) one workspace may hold. Each has its own
    #: ICPs and market ranking. Null is unlimited.
    max_websites = models.IntegerField(_("max websites per workspace"), null=True, blank=True)
    max_prospects_per_month = models.IntegerField(
        _("max prospects per month"), null=True, blank=True
    )
    #: What a workspace on this plan may spend on AI per billing period, in
    #: minor units of USD. Null is unlimited, following the quotas above --
    #: and a deliberate unlimited is different from an organization nobody
    #: has configured, which falls back to ``spend.DEFAULT_CAP_MINOR``.
    ai_monthly_cap_minor = models.BigIntegerField(
        _("AI budget per period (minor units)"),
        null=True,
        blank=True,
        help_text=_("Null means no cap. Zero is not a cap of zero -- it is read as no cap."),
    )

    is_public = models.BooleanField(_("publicly selectable"), default=True)
    sort_order = models.IntegerField(_("sort order"), default=0)

    class Meta:
        verbose_name = _("plan")
        verbose_name_plural = _("plans")
        ordering = ["sort_order", "monthly_price_minor"]

    def __str__(self) -> str:
        return self.name

    @property
    def monthly_price(self) -> Decimal:
        return Decimal(self.monthly_price_minor) / 100


class SubscriptionStatus(models.TextChoices):
    TRIALING = "trialing", _("Trialing")
    ACTIVE = "active", _("Active")
    PAST_DUE = "past_due", _("Past due")
    PAUSED = "paused", _("Paused")
    CANCELED = "canceled", _("Canceled")


class Subscription(TenantOwnedModel):
    """One organization's current plan."""

    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(
        _("status"),
        max_length=32,
        choices=SubscriptionStatus.choices,
        default=SubscriptionStatus.TRIALING,
    )

    provider = models.CharField(
        _("provider"),
        max_length=32,
        choices=PaymentProvider.choices,
        default=PaymentProvider.MANUAL,
    )
    provider_customer_id = models.CharField(_("provider customer id"), max_length=200, blank=True)
    provider_subscription_id = models.CharField(
        _("provider subscription id"), max_length=200, blank=True
    )

    seats = models.IntegerField(_("seats"), default=1)
    #: Raises or lowers this one workspace's AI budget without editing the
    #: plan everybody else is on. Null defers to the plan.
    #:
    #: A nullable integer has two states and the product needs three --
    #: "use the plan's", "use this number", and "no cap at all" -- so the
    #: third gets its own flag below. Overloading null to mean both "defer"
    #: and "unlimited" is how a workspace ends up uncapped because somebody
    #: meant to reset it.
    ai_cap_minor_override = models.BigIntegerField(
        _("AI budget override (minor units)"), null=True, blank=True
    )
    #: Explicitly no cap for this workspace, whatever the plan says. Beats
    #: the override and the plan.
    ai_cap_unlimited = models.BooleanField(_("no AI budget cap"), default=False)
    currency = models.CharField(_("currency"), max_length=3, default="USD")

    #: Stop renewing at the end of the paid period. Access continues until
    #: then: somebody who cancels on the 3rd has paid for the 30th.
    cancel_at_period_end = models.BooleanField(_("cancel at period end"), default=False)
    #: A downgrade chosen mid-period takes effect at the next renewal, not at
    #: once, for the same reason.
    pending_plan = models.ForeignKey(
        Plan, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    #: When a failed renewal stops being a grace period and becomes a downgrade.
    grace_ends_at = models.DateTimeField(_("grace ends at"), null=True, blank=True)

    current_period_start = models.DateTimeField(_("period start"), null=True, blank=True)
    current_period_end = models.DateTimeField(_("period end"), null=True, blank=True)
    trial_ends_at = models.DateTimeField(_("trial ends at"), null=True, blank=True)
    canceled_at = models.DateTimeField(_("canceled at"), null=True, blank=True)

    class Meta:
        verbose_name = _("subscription")
        verbose_name_plural = _("subscriptions")
        constraints = [
            # An organization has exactly one live subscription at a time.
            models.UniqueConstraint(
                fields=["organization"],
                condition=~models.Q(status="canceled"),
                name="subscription_one_live_per_org",
            )
        ]

    def __str__(self) -> str:
        return f"{self.organization} on {self.plan} ({self.status})"

    @property
    def is_live(self) -> bool:
        return self.status in {SubscriptionStatus.TRIALING, SubscriptionStatus.ACTIVE}


class CreditEntryReason(models.TextChoices):
    PLAN_ALLOWANCE = "plan_allowance", _("Monthly plan allowance")
    PURCHASE = "purchase", _("Credit purchase")
    ADJUSTMENT = "adjustment", _("Manual adjustment")
    REFUND = "refund", _("Refund")
    CONSUMPTION = "consumption", _("Consumption")
    EXPIRY = "expiry", _("Expiry")


class CreditEntry(TenantOwnedModel):
    """Append-only credit ledger. Positive grants, negative consumption."""

    amount = models.IntegerField(
        _("amount"), help_text=_("Positive to grant credits, negative to consume them.")
    )
    reason = models.CharField(_("reason"), max_length=32, choices=CreditEntryReason.choices)
    description = models.CharField(_("description"), max_length=255, blank=True)

    # What consumed the credits, for the per-feature cost reporting in PRD
    # section 59.
    feature = models.CharField(_("feature"), max_length=64, blank=True)
    reference = models.CharField(_("reference"), max_length=200, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="credit_entries_created",
    )

    class Meta:
        verbose_name = _("credit entry")
        verbose_name_plural = _("credit ledger")
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["organization", "-created_at"], name="credit_org_created_idx"),
            models.Index(fields=["organization", "feature"], name="credit_org_feature_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.amount:+d} credits ({self.reason})"

    @staticmethod
    def balance_for(organization: object) -> int:
        organization_id = getattr(organization, "pk", organization)
        total = CreditEntry.all_objects.filter(organization_id=organization_id).aggregate(
            total=Sum("amount")
        )["total"]
        return int(total or 0)


class UsageRecord(TenantOwnedModel):
    """Metered usage, recorded whether or not it is billed.

    Kept separate from the credit ledger because the two answer different
    questions: this one is "what did this tenant consume", the ledger is "what
    did they pay for". Reconciling them is how overage billing works later.
    """

    metric = models.CharField(_("metric"), max_length=64, db_index=True)
    quantity = models.BigIntegerField(_("quantity"), default=0)
    unit = models.CharField(_("unit"), max_length=32, blank=True)

    # AI cost attribution (PRD section 59).
    model_name = models.CharField(_("model"), max_length=100, blank=True)
    input_tokens = models.BigIntegerField(_("input tokens"), default=0)
    output_tokens = models.BigIntegerField(_("output tokens"), default=0)
    estimated_cost_minor = models.BigIntegerField(_("estimated cost (minor units)"), default=0)
    currency = models.CharField(_("currency"), max_length=3, default="USD")

    occurred_at = models.DateTimeField(_("occurred at"), db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="usage_records",
    )
    metadata = models.JSONField(_("metadata"), default=dict, blank=True)

    class Meta:
        verbose_name = _("usage record")
        verbose_name_plural = _("usage records")
        ordering = ["-occurred_at", "-id"]
        indexes = [
            models.Index(
                fields=["organization", "metric", "-occurred_at"], name="usage_org_metric_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.metric}={self.quantity} {self.unit}".strip()


class BillingProfile(TenantOwnedModel):
    """Who is being billed: tax details and the card on file.

    Only what is needed to put on a receipt and to charge a renewal. The card
    itself is held by the payment provider; here is the reference to it and the
    last four digits, which is what a customer needs to recognise it.
    """

    legal_name = models.CharField(_("legal name"), max_length=200, blank=True)
    billing_email = models.EmailField(_("billing email"), blank=True)
    tax_id = models.CharField(_("tax id"), max_length=64, blank=True)
    address = models.CharField(_("address"), max_length=300, blank=True)
    country = models.CharField(_("country"), max_length=2, blank=True)

    provider_customer_id = models.CharField(_("provider customer"), max_length=200, blank=True)
    payment_method_id = models.CharField(_("saved card reference"), max_length=200, blank=True)
    card_brand = models.CharField(_("card brand"), max_length=32, blank=True)
    card_last4 = models.CharField(_("card last 4"), max_length=4, blank=True)
    card_exp_month = models.PositiveSmallIntegerField(_("card expiry month"), null=True, blank=True)
    card_exp_year = models.PositiveSmallIntegerField(_("card expiry year"), null=True, blank=True)

    class Meta:
        verbose_name = _("billing profile")
        verbose_name_plural = _("billing profiles")
        constraints = [
            models.UniqueConstraint(fields=["organization"], name="one_billing_profile_per_org"),
        ]

    @property
    def can_charge_card(self) -> bool:
        return bool(self.provider_customer_id and self.payment_method_id)


class PaymentKind(models.TextChoices):
    SUBSCRIBE = "subscribe", _("New subscription or upgrade")
    RENEWAL = "renewal", _("Renewal")


class PaymentStatus(models.TextChoices):
    PENDING = "pending", _("Waiting for payment")
    SUCCEEDED = "succeeded", _("Paid")
    FAILED = "failed", _("Failed")
    EXPIRED = "expired", _("Expired")
    #: Money arrived but not the amount we asked for. Never grants access on
    #: its own: a person looks at it.
    MISMATCH = "mismatch", _("Needs review")
    REFUNDED = "refunded", _("Refunded")


class Payment(TenantOwnedModel):
    """One attempt to be paid, and the receipt once it is.

    Created *before* the customer is sent anywhere, with the amount we expect.
    A payment confirmation is then checked against what we asked for rather
    than trusted for its own figures, and a confirmation that matches no row
    here grants nothing.
    """

    kind = models.CharField(_("kind"), max_length=16, choices=PaymentKind.choices)
    status = models.CharField(
        _("status"), max_length=16, choices=PaymentStatus.choices, default=PaymentStatus.PENDING
    )
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="payments")
    provider = models.CharField(
        _("provider"), max_length=32, choices=PaymentProvider.choices, default=PaymentProvider.BACHS
    )

    amount_minor = models.BigIntegerField(_("amount (minor units)"))
    currency = models.CharField(_("currency"), max_length=3, default="USD")
    #: What the amount is made of, in words, for the receipt. A prorated
    #: upgrade has to say it is prorated or the number looks wrong.
    description = models.CharField(_("description"), max_length=255, blank=True)

    checkout_id = models.CharField(_("checkout id"), max_length=200, blank=True, db_index=True)
    checkout_url = models.CharField(_("checkout url"), max_length=500, blank=True)
    charge_id = models.CharField(_("charge id"), max_length=200, blank=True, db_index=True)

    period_start = models.DateTimeField(_("period start"), null=True, blank=True)
    period_end = models.DateTimeField(_("period end"), null=True, blank=True)
    paid_at = models.DateTimeField(_("paid at"), null=True, blank=True)
    failure_reason = models.CharField(_("failure reason"), max_length=255, blank=True)
    #: Assigned when paid and never before, so an unpaid attempt has none. It is
    #: derived from the row's id: unique and increasing, but with gaps (failed
    #: attempts use ids too). It is a receipt reference, not a statutory tax
    #: invoice number, and the screen does not call it one.
    receipt_number = models.CharField(_("receipt number"), max_length=32, blank=True)

    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = _("payment")
        verbose_name_plural = _("payments")
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount_minor__gte=0), name="payment_amount_not_negative"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.amount_minor} {self.currency} ({self.status})"


class WebhookEvent(BaseModel):
    """A provider event, kept so a redelivery is recognised and a mystery is traceable.

    Deliberately **not** tenant-owned: it arrives before anybody knows whose it
    is. The unique ``event_id`` is the idempotency guarantee; providers deliver
    at least once. Only a whitelisted summary is stored, never the whole body,
    which carries customer details this table has no use for.
    """

    provider = models.CharField(_("provider"), max_length=32)
    event_id = models.CharField(_("event id"), max_length=200)
    event_type = models.CharField(_("type"), max_length=100)
    occurred_at = models.DateTimeField(_("occurred at"), null=True, blank=True)
    summary = models.JSONField(_("summary"), default=dict, blank=True)
    #: ``handled``, ``ignored`` (a type we do not act on), ``unmatched`` (it
    #: names a payment we have no row for) or ``needs_review``.
    outcome = models.CharField(_("outcome"), max_length=16, default="handled")
    detail = models.CharField(_("detail"), max_length=255, blank=True)

    class Meta:
        verbose_name = _("webhook event")
        verbose_name_plural = _("webhook events")
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["provider", "event_id"], name="one_row_per_event"),
        ]
