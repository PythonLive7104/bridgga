"""Which campaigns are generating money (PRD section 46).

Section 46 names one question the dashboard must answer, and gives the chain
it has to be answered through:

    Campaign -> Prospect -> Conversation -> Meeting -> Opportunity -> Deal
    -> Customer -> Revenue

Every link in that chain can be missing, and the honest handling of a missing
link is the whole of this module.

## Unattributed revenue is reported, never hidden and never guessed

A deal reaches a campaign only if the chain is unbroken: the deal has an
opportunity, the opportunity was opened by a reply, and the conversation that
reply belongs to came from a campaign. Any break and the revenue is
**unattributed**.

Two things must not happen to that money.

It must not be **silently dropped**. A per-campaign table that sums to less
than total revenue, without saying so, implies the campaigns produced all of
it. So ``unattributed`` is a row in the report, with its own total and a
count, and ``accounts_for_everything`` is False whenever it is non-zero.

It must not be **assigned to the nearest campaign**. "They were in a campaign
once" is not the same claim as "that campaign produced this sale", and a
product that blurs them tells a customer to spend more on something that did
not work.

## First touch, and it says so

The attributed campaign is the one whose message opened the conversation. No
other model is applied and none is implied: ``MODEL`` names it in the report
so nobody reads a number as multi-touch when it is not.

Multi-touch attribution needs a weighting decision that belongs to the
customer, not to this module, and inventing one would make every figure here
an unexplainable artefact of a choice nobody made.

## Booked and recognised are never added

``Deal.amount_minor`` is what was signed. ``RevenueEvent`` is money that
moved. Both are reported per campaign, in separate fields, per currency. A
single "revenue" number covering both would report a year of contracted
subscription payments as this month's takings.

## What the product knows about cost, and what it does not

Section 46 asks for CAC and ROI. The only cost this platform observes is its
own AI spend, in ``billing.UsageRecord``. Salaries, advertising, provider
fees and everything else are invisible to it.

A number computed from AI spend alone and labelled CAC would be wrong by
roughly the cost of a salesperson, in the flattering direction. So this
module computes **platform spend per customer** and **return on platform
spend**, names them that, and attaches ``CostBasis`` listing exactly what is
and is not in them. Section 8.9's rule, applied to the two numbers a founder
is most likely to repeat to an investor.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from django.db.models import Count, Sum
from django.utils.translation import gettext, gettext_lazy

from apps.common.tenancy import tenant_context
from apps.revenue.models import RECOGNISED_KINDS, Deal, RevenueEvent

#: The attribution model in force, named in every report so a reader cannot
#: mistake it for one of the others.
MODEL = "first touch: the campaign whose message opened the conversation"

#: What the platform can see of a customer's costs, and what it cannot.
#: Printed next to every cost-derived figure.
COST_INCLUDES = ("AI model usage billed through this platform",)
COST_EXCLUDES = (
    gettext_lazy("salaries and commission"),
    gettext_lazy("advertising spend"),
    gettext_lazy("email and data provider fees"),
    gettext_lazy("everything else the business spends"),
)


@dataclass(frozen=True, slots=True)
class Money:
    currency: str
    minor: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {"currency": self.currency, "minor": self.minor}


def _merge(groups: Any) -> list[Money]:
    """Per-currency totals, never crossing currencies."""
    totals: dict[str, int] = defaultdict(int)
    for group in groups:
        for item in group:
            totals[item.currency] += item.minor
    return [Money(code, total) for code, total in sorted(totals.items())]


@dataclass
class CostBasis:
    """What a cost figure is made of, carried with it.

    ``complete`` is always False and that is not a placeholder: the platform
    cannot see a customer's payroll, so no figure derived from what it does
    see is a complete cost. Saying so in the data stops a screen from
    quietly dropping the caveat.
    """

    includes: tuple[str, ...] = COST_INCLUDES
    excludes: tuple[str, ...] = COST_EXCLUDES

    @property
    def complete(self) -> bool:
        return False

    @property
    def caveat(self) -> str:
        excluded = ", ".join(str(item) for item in self.excludes[:-1])
        excluded += gettext(" and ") + str(self.excludes[-1])
        return gettext(
            "Platform AI spend only. It excludes %(excluded)s, so this is a floor "
            "rather than a cost."
        ) % {"excluded": excluded}

    def as_dict(self) -> dict[str, Any]:
        return {
            "includes": list(self.includes),
            "excludes": [str(item) for item in self.excludes],
            "complete": self.complete,
            "caveat": self.caveat,
        }


@dataclass
class CampaignRevenue:
    """What one campaign produced, with booked and recognised kept apart."""

    campaign_id: str = ""
    campaign_name: str = ""
    #: Agreements signed. A commitment, not money.
    booked: list[Money] = field(default_factory=list)
    #: Money that actually moved, refunds included as negatives.
    recognised: list[Money] = field(default_factory=list)
    deals: int = 0
    customers: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "campaign_id": self.campaign_id,
            "campaign_name": self.campaign_name,
            "booked": [item.as_dict() for item in self.booked],
            "recognised": [item.as_dict() for item in self.recognised],
            "deals": self.deals,
            "customers": self.customers,
        }


@dataclass
class RevenueReport:
    """Section 46's answer, with everything it cannot attribute named."""

    campaigns: list[CampaignRevenue] = field(default_factory=list)
    #: Deals whose chain back to a campaign is broken. A row, not a silence.
    unattributed: CampaignRevenue = field(
        default_factory=lambda: CampaignRevenue(campaign_name="Not attributable to a campaign")
    )
    model: str = MODEL
    basis: CostBasis = field(default_factory=CostBasis)
    #: Platform spend over the same period, per currency.
    platform_spend: list[Money] = field(default_factory=list)
    customers: int = 0

    @property
    def accounts_for_everything(self) -> bool:
        """Whether every deal reached a campaign.

        False whenever anything is unattributed, which is most of the time
        and is fine. What is not fine is a per-campaign table that looks
        complete when it is not.
        """
        return self.unattributed.deals == 0

    @property
    def total_booked(self) -> list[Money]:
        return _merge([row.booked for row in [*self.campaigns, self.unattributed]])

    @property
    def total_recognised(self) -> list[Money]:
        return _merge([row.recognised for row in [*self.campaigns, self.unattributed]])

    def spend_per_customer(self) -> list[Money]:
        """Platform spend divided by customers won.

        **Not CAC.** It omits every cost the platform cannot see, which is
        most of them. ``basis`` travels with it and says so.

        Empty when there are no customers: dividing by zero customers is
        undefined, and showing the whole spend as the cost of acquiring
        nobody is a number that means nothing.
        """
        if not self.customers:
            return []
        return [Money(item.currency, item.minor // self.customers) for item in self.platform_spend]

    def return_on_platform_spend(self) -> dict[str, float]:
        """Recognised revenue over platform spend, per currency.

        **Not ROI**, for the same reason, and in the flattering direction:
        leaving salaries out of the denominator inflates it. Only computed
        where both figures are in the same currency -- a ratio of naira
        revenue to dollar spend is not a ratio.
        """
        spend = {item.currency: item.minor for item in self.platform_spend if item.minor > 0}
        return {
            item.currency: round(item.minor / spend[item.currency], 2)
            for item in self.total_recognised
            if item.currency in spend
        }

    def as_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "campaigns": [row.as_dict() for row in self.campaigns],
            "unattributed": self.unattributed.as_dict(),
            # The flag a screen must read before it draws a pie chart.
            "accounts_for_everything": self.accounts_for_everything,
            "totals": {
                "booked": [item.as_dict() for item in self.total_booked],
                "recognised": [item.as_dict() for item in self.total_recognised],
                "customers": self.customers,
            },
            "cost": {
                "platform_spend": [item.as_dict() for item in self.platform_spend],
                "spend_per_customer": [item.as_dict() for item in self.spend_per_customer()],
                "return_on_platform_spend": self.return_on_platform_spend(),
                "basis": self.basis.as_dict(),
            },
        }


# --------------------------------------------------------------------------- #
# The chain
# --------------------------------------------------------------------------- #


@dataclass
class Chain:
    """How one deal reaches a campaign, link by link, or where it stops."""

    deal_id: str = ""
    campaign_id: str = ""
    campaign_name: str = ""
    opportunity_id: str = ""
    conversation_id: str = ""
    meeting_id: str = ""
    #: Where the chain broke. Empty when it did not.
    broken_at: str = ""

    @property
    def attributed(self) -> bool:
        return bool(self.campaign_id)

    def as_dict(self) -> dict[str, Any]:
        return {
            "deal_id": self.deal_id,
            "campaign_id": self.campaign_id,
            "campaign_name": self.campaign_name,
            "opportunity_id": self.opportunity_id,
            "conversation_id": self.conversation_id,
            "meeting_id": self.meeting_id,
            "attributed": self.attributed,
            "broken_at": self.broken_at,
        }


def chain_for(deal: Deal) -> Chain:
    """Walk one deal back towards a campaign, recording where it stops.

    The break is named rather than merely reported as "unattributed",
    because the two common breaks need different work: no opportunity means
    somebody recorded a deal outside the pipeline, and no campaign means the
    conversation started another way. Only the first is a data-entry
    problem.
    """
    chain = Chain(deal_id=str(deal.public_id))

    opportunity = deal.opportunity
    if opportunity is None:
        chain.broken_at = "the deal is not linked to an opportunity"
        return chain
    chain.opportunity_id = str(opportunity.public_id)

    if opportunity.conversation_id:
        chain.conversation_id = str(opportunity.conversation.public_id)

    meeting = opportunity.meetings.order_by("starts_at").first()
    if meeting is not None:
        chain.meeting_id = str(meeting.public_id)

    campaign = opportunity.campaign
    if campaign is None:
        chain.broken_at = "the opportunity did not come from a campaign"
        return chain

    chain.campaign_id = str(campaign.public_id)
    chain.campaign_name = campaign.name
    return chain


# --------------------------------------------------------------------------- #
# The report
# --------------------------------------------------------------------------- #


def platform_spend(
    *, organization: Any, since: datetime | None = None, until: datetime | None = None
) -> list[Money]:
    """What this organization has spent on the platform's AI, per currency.

    The only cost the platform observes. ``CostBasis`` is what stops it
    being read as the cost of running a sales team.
    """
    from apps.billing.models import UsageRecord

    with tenant_context(organization=organization):
        rows = UsageRecord.objects.all()
        if since is not None:
            rows = rows.filter(occurred_at__gte=since)
        if until is not None:
            rows = rows.filter(occurred_at__lte=until)
        totals = rows.values("currency").annotate(total=Sum("estimated_cost_minor"))
    return [
        Money(row["currency"] or "USD", int(row["total"] or 0))
        for row in sorted(totals, key=lambda item: item["currency"] or "")
    ]


def report(
    *,
    organization: Any,
    since: datetime | None = None,
    until: datetime | None = None,
) -> RevenueReport:
    """Section 46's table: money per campaign, with the gaps named.

    ``since`` and ``until`` bound **both** the deals and the platform spend,
    so a ratio compares the same period on both sides. Comparing this
    quarter's revenue against all-time spend is a way to make a product look
    bad; the reverse is a way to make it look good, and neither is an
    answer.
    """
    from apps.revenue.models import Customer

    built = RevenueReport()

    with tenant_context(organization=organization):
        deals = (
            Deal.objects.select_related(
                "opportunity", "opportunity__campaign", "opportunity__conversation", "customer"
            )
            .all()
            .order_by("signed_on")
        )
        if since is not None:
            deals = deals.filter(signed_on__gte=since.date())
        if until is not None:
            deals = deals.filter(signed_on__lte=until.date())

        recognised = RevenueEvent.objects.filter(kind__in=RECOGNISED_KINDS)
        if since is not None:
            recognised = recognised.filter(occurred_at__gte=since)
        if until is not None:
            recognised = recognised.filter(occurred_at__lte=until)

        received: dict[int, list[Money]] = defaultdict(list)
        for row in recognised.values("deal_id", "currency").annotate(total=Sum("amount_minor")):
            received[row["deal_id"]].append(Money(row["currency"], int(row["total"] or 0)))

        buckets: dict[str, CampaignRevenue] = {}
        booked: dict[str, list[Money]] = defaultdict(list)
        earned: dict[str, list[Money]] = defaultdict(list)
        customers: dict[str, set[int]] = defaultdict(set)

        for deal in deals:
            chain = chain_for(deal)
            key = chain.campaign_id or ""
            if key and key not in buckets:
                buckets[key] = CampaignRevenue(
                    campaign_id=chain.campaign_id, campaign_name=chain.campaign_name
                )

            target = buckets[key] if key else built.unattributed
            target.deals += 1
            booked[key].append(Money(deal.currency, deal.amount_minor))
            earned[key].extend(received.get(deal.pk, []))
            customers[key].add(deal.customer_id)

        # The unattributed bucket is filled from the same tables under the
        # empty key, so it can never be forgotten by a change that only
        # touches the campaign path.
        for key, row in [*buckets.items(), ("", built.unattributed)]:
            row.booked = _merge([booked[key]])
            row.recognised = _merge([earned[key]])
            row.customers = len(customers[key])

        built.campaigns = sorted(
            buckets.values(),
            # Most money first, within a currency-agnostic ordering: the
            # largest recognised total, then the largest booked. Not by deal
            # count -- section 8.8 forbids volume leading a revenue table.
            key=lambda row: (
                -max((item.minor for item in row.recognised), default=0),
                -max((item.minor for item in row.booked), default=0),
                row.campaign_name,
            ),
        )
        built.customers = Customer.objects.count()

    built.platform_spend = platform_spend(organization=organization, since=since, until=until)
    return built


def paying_people(*, organization: Any) -> set[int]:
    """Person ids behind at least one deal.

    The join the experiment report's ``paid`` column needs. Through the
    opportunity, because that is where a person is attached: a deal names a
    company, and a company is not who answered the email.
    """
    with tenant_context(organization=organization):
        return {
            person_id
            for person_id in Deal.objects.filter(
                opportunity__isnull=False, opportunity__person__isnull=False
            ).values_list("opportunity__person_id", flat=True)
            if person_id is not None
        }


def customer_counts(*, organization: Any) -> dict[str, int]:
    """Active and churned, for the customers screen."""
    from apps.revenue.models import Customer, CustomerStatus

    with tenant_context(organization=organization):
        rows = Customer.objects.values("status").annotate(total=Count("pk"))
        counts = {row["status"]: row["total"] for row in rows}
    return {
        "active": counts.get(CustomerStatus.ACTIVE, 0),
        "churned": counts.get(CustomerStatus.CHURNED, 0),
    }


__all__ = [
    "COST_EXCLUDES",
    "COST_INCLUDES",
    "MODEL",
    "CampaignRevenue",
    "Chain",
    "CostBasis",
    "Money",
    "RevenueReport",
    "chain_for",
    "customer_counts",
    "paying_people",
    "platform_spend",
    "report",
]
