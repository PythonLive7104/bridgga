"""Signing deals and recording money (PRD sections 46 and 80).

## Winning a deal is one act, and it asks for a number

When an opportunity reaches a won stage the product has an estimate on the
card and no agreement. ``sign`` is the step that turns one into the other,
and it **requires an amount**: a deal recorded at the opportunity's estimate
would silently promote a forecast into a result, and the revenue report would
then be a report of what somebody once hoped.

The estimate is kept as the default the screen offers, not as the value the
code assumes.

## Nothing is created automatically by a stage change

Moving a card to Won does not create a deal. ADR 0021 already keeps machines
out of stage decisions; this is the other direction, and the reason is
different: a deal is a legal and financial record with an amount somebody is
accountable for, and inventing one from a drag is how a revenue figure
becomes untrustworthy in week one.

The pipeline shows a won opportunity with no deal as exactly that --
something still owed -- rather than filling it in.

## Revenue is appended, and a refund is a negative row

Never an edit. The history has to still show that money arrived and later
went back, because that is what somebody reconciling a disputed figure needs
(ADR 0005's reasoning about the credit ledger).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import structlog
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.audit.services import record_audit
from apps.common.currencies import UnsupportedCurrency, normalize_currency
from apps.common.tenancy import tenant_context
from apps.revenue.models import (
    Customer,
    CustomerStatus,
    Deal,
    DealKind,
    DealStatus,
    RevenueEvent,
    RevenueKind,
    customer_for,
)

#: The kind as a word in a sentence, in the reader's language.
_KIND_WORDS = {
    "refund": _("refund"),
    "credit": _("credit"),
    "payment": _("payment"),
    "invoiced": _("invoice"),
}

logger = structlog.get_logger(__name__)


class RevenueError(Exception):
    """A rule about money was broken. Carries a sentence for a user."""


@dataclass
class Signed:
    deal: Deal | None = None
    customer: Customer | None = None
    created_customer: bool = False
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.deal is not None


def sign(
    *,
    organization: Any,
    company: Any,
    amount_minor: int,
    currency: str,
    opportunity: Any = None,
    name: str = "",
    kind: str = DealKind.NEW,
    signed_on: date | None = None,
    starts_on: date | None = None,
    ends_on: date | None = None,
    term_months: int | None = None,
    owner: Any = None,
    created_by: Any = None,
    notes: str = "",
) -> Signed:
    """Record an agreement, and make the company a customer if it is not.

    The amount is required and is not defaulted from the opportunity's
    estimate. An estimate is what somebody hoped to sell; this is what was
    signed, and the difference between them is most of what a revenue report
    is for.
    """
    if amount_minor is None or amount_minor < 0:
        raise RevenueError("A deal needs an agreed amount. An estimate is not an agreement.")
    if not currency:
        raise RevenueError("A deal needs a currency. 400000 is not an amount on its own.")
    try:
        currency = normalize_currency(currency)
    except UnsupportedCurrency as exc:
        raise RevenueError(str(exc)) from exc

    when = signed_on or timezone.localdate()

    with tenant_context(organization=organization), transaction.atomic():
        if opportunity is not None and Deal.objects.filter(opportunity=opportunity).exists():
            return Signed(
                deal=Deal.objects.get(opportunity=opportunity),
                reason="That opportunity already has a deal. A second agreement is a renewal.",
            )

        existed = Customer.objects.filter(company=company).exists()
        customer = customer_for(organization=organization, company=company, at=when)
        if not existed and customer.became_customer_on > when:
            # Backdating the first deal moves the anniversary. "How long
            # have they been with us" is measured from the earliest
            # signature, not from whichever row was typed first.
            customer.became_customer_on = when
            customer.save(update_fields=["became_customer_on", "updated_at"])

        deal = Deal.objects.create(
            organization=organization,
            opportunity=opportunity,
            customer=customer,
            company=company,
            name=name.strip()[:200] or f"{getattr(company, 'name', 'Deal')} — {when:%b %Y}",
            kind=kind,
            amount_minor=int(amount_minor),
            currency=currency.upper()[:3],
            signed_on=when,
            starts_on=starts_on,
            ends_on=ends_on,
            term_months=term_months,
            owner=owner if getattr(owner, "pk", None) else None,
            created_by=created_by if getattr(created_by, "pk", None) else None,
            notes=notes,
        )

    record_audit(
        organization=organization,
        action="revenue.deal_signed",
        actor=created_by,
        target=deal,
        metadata={"amount_minor": deal.amount_minor, "currency": deal.currency, "kind": kind},
    )
    logger.info(
        "deal_signed",
        organization_id=str(organization.public_id),
        kind=kind,
        currency=deal.currency,
        new_customer=not existed,
    )
    return Signed(deal=deal, customer=customer, created_customer=not existed)


def record_revenue(
    *,
    deal: Deal,
    amount_minor: int,
    kind: str = RevenueKind.PAYMENT,
    currency: str = "",
    occurred_at: Any = None,
    reference: str = "",
    description: str = "",
    source: str = "",
    recorded_by: Any = None,
) -> RevenueEvent:
    """Append one movement of money against a deal.

    A refund or a credit must be given as a **negative** amount, and the
    database enforces it. A mistyped sign would otherwise turn money going
    out into revenue, which is the error most likely to survive review
    because the total looks healthier.

    Idempotent on ``reference``: importing the same statement twice is a
    normal accident and must not double the revenue.
    """
    organization = deal.organization
    try:
        currency = normalize_currency(currency, default=deal.currency)
    except UnsupportedCurrency as exc:
        raise RevenueError(str(exc)) from exc

    if kind in {RevenueKind.REFUND, RevenueKind.CREDIT} and amount_minor > 0:
        raise RevenueError(
            _(
                "An entry of type '%(kind)s' is money going out, so it is recorded as "
                "a negative amount."
            )
            % {"kind": _KIND_WORDS.get(str(kind), str(kind))}
        )
    if kind in {RevenueKind.PAYMENT, RevenueKind.INVOICED} and amount_minor < 0:
        raise RevenueError(
            _("An entry of type '%(kind)s' cannot be negative. Record a refund instead.")
            % {"kind": _KIND_WORDS.get(str(kind), str(kind))}
        )

    with tenant_context(organization=organization):
        try:
            with transaction.atomic():
                event = RevenueEvent.objects.create(
                    organization=organization,
                    deal=deal,
                    customer=deal.customer,
                    kind=kind,
                    amount_minor=int(amount_minor),
                    currency=currency,
                    occurred_at=occurred_at or timezone.now(),
                    reference=reference.strip()[:200],
                    description=description[:300],
                    source=source[:32],
                    recorded_by=recorded_by if getattr(recorded_by, "pk", None) else None,
                )
        except IntegrityError:
            existing = RevenueEvent.objects.filter(reference=reference).first()
            if existing is not None and reference:
                return existing
            raise

    record_audit(
        organization=organization,
        action="revenue.recorded",
        actor=recorded_by,
        target=event,
        metadata={"kind": kind, "amount_minor": event.amount_minor, "currency": currency},
    )
    return event


def churn(
    *, customer: Customer, on: date | None = None, reason: str = "", by: Any = None
) -> Customer:
    """Mark a customer as gone, and close their running deals.

    The row stays. A churned customer with a date and a reason is the most
    informative line in the table, and deleting it makes retention
    unmeasurable while making the numbers look better -- which is the
    combination to be most suspicious of.
    """
    when = on or timezone.localdate()

    with tenant_context(organization=customer.organization), transaction.atomic():
        customer.status = CustomerStatus.CHURNED
        customer.churned_on = when
        customer.churn_reason = reason[:300]
        customer.save(update_fields=["status", "churned_on", "churn_reason", "updated_at"])
        Deal.objects.filter(customer=customer, status=DealStatus.ACTIVE).update(
            status=DealStatus.CANCELLED, updated_at=timezone.now()
        )

    record_audit(
        organization=customer.organization,
        action="revenue.customer_churned",
        actor=by,
        target=customer,
        metadata={"reason": reason[:120]},
    )
    return customer


def reactivate(*, customer: Customer, by: Any = None) -> Customer:
    """They came back. ``became_customer_on`` does not move."""
    with tenant_context(organization=customer.organization):
        customer.status = CustomerStatus.ACTIVE
        customer.churned_on = None
        customer.churn_reason = ""
        customer.save(update_fields=["status", "churned_on", "churn_reason", "updated_at"])
    record_audit(
        organization=customer.organization,
        action="revenue.customer_reactivated",
        actor=by,
        target=customer,
    )
    return customer


def opportunities_awaiting_a_deal(*, organization: Any) -> Any:
    """Won opportunities with no deal recorded against them.

    Shown as owed work rather than filled in from the estimate. A pipeline
    that quietly turned a drag into a signed agreement would make the
    revenue report a report of what somebody hoped.
    """
    from apps.pipeline.models import Opportunity, StageKind

    with tenant_context(organization=organization):
        return (
            Opportunity.objects.filter(stage__kind=StageKind.WON, deal__isnull=True)
            .select_related("company", "person", "stage")
            .order_by("-closed_at")
        )


__all__ = [
    "RevenueError",
    "Signed",
    "churn",
    "opportunities_awaiting_a_deal",
    "reactivate",
    "record_revenue",
    "sign",
]
