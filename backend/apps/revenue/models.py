"""Deals, customers and money received (PRD sections 46 and 80).

Section 80 names four entities in a chain -- Opportunity, Deal, Customer,
RevenueEvent -- and section 46 asks the chain to answer one question: *which
campaigns are generating money?*

Three distinctions make the difference between an answer and a flattering
number, and all three are enforced by the shape of these models.

## An estimate is not an agreement

``Opportunity.value_minor`` is what somebody hoped to sell. ``Deal.amount_minor``
is what was signed. They are routinely different and the second is the only
one that may appear in a revenue figure.

Keeping the estimate on the opportunity and the agreed amount on the deal is
what lets the product show both and say which is which, instead of quietly
promoting a forecast into a result the moment a card reaches Won.

## An agreement is not money received

A signed annual contract worth 12,000 is **not** 12,000 of revenue today. It
is a commitment that produces revenue over a year, and some of it may never
arrive.

So ``Deal.amount_minor`` is *booked* and ``RevenueEvent`` is *recognised*, and
nothing in this product ever adds them together. A dashboard that did would
report a year of hoped-for subscription payments as this month's takings --
which is the single most flattering mistake a revenue screen can make, and
the one a founder will believe.

## A ledger, not a balance

``RevenueEvent`` is append-only, for the reason ADR 0005 gives about credits:
a figure that can be overwritten cannot be reconciled when somebody disputes
it. A refund is a negative row, not an edit, so the history still shows that
money arrived and then went back.

## Money is minor units plus a currency

ADR 0005 again, and the same consequence as the pipeline board: a total
across currencies is not a number. Every sum here is per currency.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.common.models import TenantOwnedModel


class CustomerStatus(models.TextChoices):
    ACTIVE = "active", _("Active")
    #: Stopped paying. Kept, with the date and the reason: a churned
    #: customer is the most informative row in the table.
    CHURNED = "churned", _("Churned")


class Customer(TenantOwnedModel):
    """A company that has signed at least one deal.

    A row rather than a flag on ``Company``, because becoming a customer has
    a date, an end, and a reason for the end -- none of which a boolean can
    hold, and all of which are what somebody asks about later.
    """

    company = models.OneToOneField(
        "companies.Company",
        verbose_name=_("company"),
        on_delete=models.CASCADE,
        related_name="customer",
    )
    status = models.CharField(
        _("status"), max_length=10, choices=CustomerStatus.choices, default=CustomerStatus.ACTIVE
    )
    #: When the first deal was signed. Set once and never moved: "how long
    #: have they been with us" is measured from here.
    became_customer_on = models.DateField(_("customer since"), default=date.today)
    churned_on = models.DateField(_("churned on"), null=True, blank=True)
    churn_reason = models.CharField(_("why they left"), max_length=300, blank=True)

    owner = models.ForeignKey(
        "accounts.User",
        verbose_name=_("owner"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="customers",
    )
    notes = models.TextField(_("notes"), blank=True)

    class Meta:
        verbose_name = _("customer")
        verbose_name_plural = _("customers")
        ordering = ["-became_customer_on"]
        indexes = [
            models.Index(fields=["organization", "status"], name="customer_status_idx"),
        ]

    def __str__(self) -> str:
        return str(self.company)

    @property
    def is_active(self) -> bool:
        return self.status == CustomerStatus.ACTIVE


class DealKind(models.TextChoices):
    """What sort of agreement this is.

    Separated because they answer different questions and mixing them makes
    growth unreadable: new business is acquisition, expansion is product, and
    renewal is retention. A single "revenue" number hides which one is
    working.
    """

    NEW = "new", _("New business")
    RENEWAL = "renewal", _("Renewal")
    EXPANSION = "expansion", _("Expansion")


class DealStatus(models.TextChoices):
    ACTIVE = "active", _("Running")
    #: Ran its term. Not a failure.
    COMPLETED = "completed", _("Finished")
    #: Ended early.
    CANCELLED = "cancelled", _("Cancelled")


class Deal(TenantOwnedModel):
    """One signed agreement, with the amount that was actually agreed."""

    #: The pursuit this came from, where there was one. OneToOne: winning an
    #: opportunity twice is not a thing, and a second agreement with the same
    #: customer is a renewal or an expansion with its own row.
    #:
    #: Nullable, because a deal can exist without one -- an inbound customer
    #: who signed without ever being a card on the board is still revenue,
    #: and refusing to record them would make the revenue total wrong in
    #: order to keep the chain tidy.
    opportunity = models.OneToOneField(
        "pipeline.Opportunity",
        verbose_name=_("opportunity"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="deal",
    )
    customer = models.ForeignKey(
        Customer,
        verbose_name=_("customer"),
        on_delete=models.CASCADE,
        related_name="deals",
    )
    company = models.ForeignKey(
        "companies.Company",
        verbose_name=_("company"),
        on_delete=models.CASCADE,
        related_name="deals",
    )

    name = models.CharField(_("name"), max_length=200)
    kind = models.CharField(
        _("kind"), max_length=12, choices=DealKind.choices, default=DealKind.NEW
    )
    status = models.CharField(
        _("status"), max_length=12, choices=DealStatus.choices, default=DealStatus.ACTIVE
    )

    #: **Booked**, not recognised. The total value of the agreement. Never
    #: added to ``RevenueEvent`` amounts -- see the module docstring.
    amount_minor = models.BigIntegerField(_("agreed amount"))
    currency = models.CharField(_("currency"), max_length=3)

    signed_on = models.DateField(_("signed"), default=date.today)
    starts_on = models.DateField(_("starts"), null=True, blank=True)
    ends_on = models.DateField(_("ends"), null=True, blank=True)
    #: Null for a one-off. Used to say what a contract is worth per month
    #: without pretending that is money received.
    term_months = models.PositiveSmallIntegerField(_("term in months"), null=True, blank=True)

    owner = models.ForeignKey(
        "accounts.User",
        verbose_name=_("owner"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="deals",
    )
    created_by = models.ForeignKey(
        "accounts.User",
        verbose_name=_("created by"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="deals_created",
    )
    notes = models.TextField(_("notes"), blank=True)

    class Meta:
        verbose_name = _("deal")
        verbose_name_plural = _("deals")
        ordering = ["-signed_on", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_minor__gte=0), name="deal_amount_is_not_negative"
            ),
            models.CheckConstraint(
                condition=~Q(currency=""), name="deal_amount_carries_a_currency"
            ),
            models.CheckConstraint(
                condition=Q(ends_on__isnull=True)
                | Q(starts_on__isnull=True)
                | Q(ends_on__gte=models.F("starts_on")),
                name="deal_ends_after_it_starts",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "signed_on"], name="deal_signed_idx"),
            models.Index(fields=["organization", "status"], name="deal_status_idx"),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def monthly_minor(self) -> int | None:
        """The agreement's value per month, or None for a one-off.

        None rather than the full amount: a one-off payment is not monthly
        recurring revenue, and a product that treats it as such reports a
        run rate that falls off a cliff next month.
        """
        if not self.term_months:
            return None
        return self.amount_minor // self.term_months


class RevenueKind(models.TextChoices):
    """What a row of the ledger is.

    ``INVOICED`` is here and is deliberately **not** counted as received.
    An invoice is a claim on somebody; cash is cash. Products that conflate
    them report revenue that later has to be taken back.
    """

    PAYMENT = "payment", _("Money received")
    INVOICED = "invoiced", _("Invoiced, not yet paid")
    REFUND = "refund", _("Refunded")
    CREDIT = "credit", _("Credit note")


#: Kinds that mean money actually moved. The only ones a "revenue" figure
#: may sum. A refund is included because it moved the other way and a
#: negative row has to reduce the total.
RECOGNISED_KINDS = frozenset({RevenueKind.PAYMENT, RevenueKind.REFUND})


class RevenueEvent(TenantOwnedModel):
    """One movement of money, appended and never edited.

    A refund is a **negative row**, not a correction of the payment. The
    history then still shows that money arrived and later went back, which
    is what somebody reconciling a disputed figure needs to see (ADR 0005's
    reasoning about the credit ledger, applied to the thing customers argue
    about most).
    """

    deal = models.ForeignKey(
        Deal,
        verbose_name=_("deal"),
        on_delete=models.CASCADE,
        related_name="revenue",
    )
    customer = models.ForeignKey(
        Customer,
        verbose_name=_("customer"),
        on_delete=models.CASCADE,
        related_name="revenue",
    )

    kind = models.CharField(
        _("kind"), max_length=12, choices=RevenueKind.choices, default=RevenueKind.PAYMENT
    )
    #: Negative for a refund or a credit. Signed rather than paired with a
    #: direction flag, so a SUM is the answer rather than a CASE.
    amount_minor = models.BigIntegerField(_("amount"))
    currency = models.CharField(_("currency"), max_length=3)
    occurred_at = models.DateTimeField(_("when"), default=timezone.now, db_index=True)

    #: The customer's own identifier -- an invoice number, a provider's
    #: payment id. Unique per organization where given, so importing the
    #: same statement twice does not double the revenue.
    reference = models.CharField(_("reference"), max_length=200, blank=True)
    description = models.CharField(_("description"), max_length=300, blank=True)
    source = models.CharField(_("source"), max_length=32, blank=True)

    recorded_by = models.ForeignKey(
        "accounts.User",
        verbose_name=_("recorded by"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="revenue_events",
    )

    class Meta:
        verbose_name = _("revenue event")
        verbose_name_plural = _("revenue events")
        ordering = ["-occurred_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "reference"],
                condition=~Q(reference=""),
                name="one_revenue_event_per_reference",
            ),
            models.CheckConstraint(
                condition=~Q(currency=""), name="revenue_amount_carries_a_currency"
            ),
            # A payment is money in and a refund is money out. Without this,
            # a mistyped sign turns a refund into revenue.
            models.CheckConstraint(
                condition=(
                    Q(kind__in=["payment", "invoiced"], amount_minor__gte=0)
                    | Q(kind__in=["refund", "credit"], amount_minor__lte=0)
                ),
                name="revenue_sign_matches_its_kind",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "kind", "occurred_at"], name="revenue_period_idx"),
            models.Index(fields=["deal", "occurred_at"], name="revenue_deal_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.amount_minor} {self.currency} on {self.occurred_at:%d %b %Y}"

    @property
    def is_recognised(self) -> bool:
        """Whether this row counts as money that actually moved."""
        return self.kind in RECOGNISED_KINDS


def customer_for(*, organization: Any, company: Any, at: date | None = None) -> Customer:
    """The customer row for a company, creating it on the first deal.

    Created lazily on a signature rather than eagerly: a company is not a
    customer because somebody put it on a board, and a table of "customers"
    that includes prospects is a table nobody can use for retention.
    """
    from apps.common.tenancy import tenant_context

    with tenant_context(organization=organization):
        customer, _created = Customer.objects.get_or_create(
            organization=organization,
            company=company,
            defaults={"became_customer_on": at or timezone.localdate()},
        )
        return customer


__all__ = [
    "RECOGNISED_KINDS",
    "Customer",
    "CustomerStatus",
    "Deal",
    "DealKind",
    "DealStatus",
    "RevenueEvent",
    "RevenueKind",
    "customer_for",
]
