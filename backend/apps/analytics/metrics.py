"""Every number the product reports, and what each one may claim (PRD §47).

Section 47 lists twenty metrics across four groups. They are not equally
knowable, and the difference is the whole of this module: a screen that
renders all twenty the same way is asserting twenty equally solid facts, and
four of them are not facts at all.

Each metric declares its own state:

* **measured** — the product counted it and the number is what it says.
* **caveated** — computable, but incomplete in a way that matters, and the
  caveat travels with the value. Cost figures are the example (ADR 0023).
* **unavailable** — no source. Reported as unavailable **with the reason**,
  never as zero. Section 8.9, ADR 0009.

## Three metrics section 47 asks for that this product will not produce

**`visitors`.** The owner's decision of 2026-10-10: Bridgga does not handle
website-visitor data. No tracking snippet, no event ingestion, no visitor
identifiers. This is permanent, not pending, and the metric says so --
"coming later" would be untrue and would keep the question alive.

**`ltv`.** Lifetime value extrapolates what a customer will be worth. The
product knows revenue so far, which is a *floor*: most customers have not
finished. Reporting "revenue per customer to date" under the heading LTV
would understate it early and be read as a forecast. The floor is reported
under its own name instead.

**`proposals`.** Section 47 wants a count of deals at proposal stage, and
ADR 0021 made stage names the customer's own -- nothing in this product
matches a stage by name, so "which stage means proposal" is a question only
they can answer. The pipeline is reported per stage, and this metric names
the limitation rather than guessing from a string.

## Churn needs a denominator that exists

Churn is leavers over a population that could have left. With three
customers all signed this month, zero churn is not a 0% churn rate -- nobody
has had the chance. It reports unavailable until a window has customers in
it at the start.

## Positive replies

Section 47's "positive replies" became computable with 4.1's classifier:
`interested` and `meeting_request`. It is a **reading**, not a fact like a
reply arriving, and it is marked caveated for that reason -- ADR 0020 keeps
labels out of decisions, and this is the one place a label becomes a number.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from django.db.models import Count, Q, Sum
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext

from apps.common.tenancy import tenant_context

# --- states ---------------------------------------------------------------

MEASURED = "measured"
CAVEATED = "caveated"
UNAVAILABLE = "unavailable"

# --- groups, in section 47's order ---------------------------------------

ACQUISITION = "acquisition"
ENGAGEMENT = "engagement"
SALES = "sales"
FINANCIAL = "financial"

#: The decision that makes `visitors` permanently unavailable. Quoted rather
#: than paraphrased, because somebody will ask again and the answer is not
#: "not yet".
NO_VISITOR_DATA = gettext_lazy(
    "Bridgga does not handle website-visitor data -- no tracking snippet, no "
    "event ingestion, no visitor identifiers (owner's decision, 2026-10-10). "
    "This is permanent, not pending."
)


@dataclass
class Metric:
    """One reported number, with everything a screen needs to render it."""

    key: str
    label: str
    group: str
    state: str = MEASURED
    #: ``None`` whenever the state is not ``measured`` or ``caveated``. Never
    #: zero as a stand-in -- that is the mistake this module exists to stop.
    value: int | float | None = None
    #: Per-currency amounts, for money metrics. Never summed across
    #: currencies (ADR 0005).
    amounts: list[dict[str, Any]] = field(default_factory=list)
    unit: str = ""
    #: Why it is unavailable, or what a caveated figure excludes. Required
    #: whenever the state is not ``measured``.
    note: str = ""

    def __post_init__(self) -> None:
        if self.state != MEASURED and not self.note:
            raise ValueError(
                f"Metric {self.key!r} is {self.state} and must say why. "
                "An unexplained gap reads as a bug."
            )
        if self.state == UNAVAILABLE and (self.value is not None or self.amounts):
            raise ValueError(
                f"Metric {self.key!r} is unavailable and carries a value. "
                "Unavailable and zero are different claims."
            )

    @property
    def is_known(self) -> bool:
        return self.state in {MEASURED, CAVEATED}

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "group": self.group,
            "state": self.state,
            "value": self.value,
            "amounts": self.amounts,
            "unit": self.unit,
            "note": str(self.note),
        }


@dataclass
class MetricSet:
    metrics: list[Metric] = field(default_factory=list)
    since: datetime | None = None
    until: datetime | None = None

    def by_key(self) -> dict[str, Metric]:
        return {metric.key: metric for metric in self.metrics}

    def group(self, name: str) -> list[Metric]:
        return [metric for metric in self.metrics if metric.group == name]

    @property
    def unavailable(self) -> list[Metric]:
        return [metric for metric in self.metrics if metric.state == UNAVAILABLE]

    def as_dict(self) -> dict[str, Any]:
        return {
            "metrics": [metric.as_dict() for metric in self.metrics],
            "groups": {
                name: [metric.as_dict() for metric in self.group(name)]
                for name in (ACQUISITION, ENGAGEMENT, SALES, FINANCIAL)
            },
            # Listed separately so a screen can show "what we cannot tell you
            # and why" as a block, rather than scattering gaps through a grid
            # of numbers where they read as zeros.
            "unavailable": [metric.as_dict() for metric in self.unavailable],
            "since": self.since.isoformat() if self.since else None,
            "until": self.until.isoformat() if self.until else None,
        }


# --------------------------------------------------------------------------- #
# Computing them
# --------------------------------------------------------------------------- #


def _window(queryset: Any, field_name: str, since: Any, until: Any) -> Any:
    if since is not None:
        queryset = queryset.filter(**{f"{field_name}__gte": since})
    if until is not None:
        queryset = queryset.filter(**{f"{field_name}__lte": until})
    return queryset


def collect(
    *, organization: Any, since: datetime | None = None, until: datetime | None = None
) -> MetricSet:
    """Every section 47 metric for one organization over one window."""
    from apps.campaigns.models import ATTEMPTED_STATUSES, Message
    from apps.leads.models import Lead, LeadStatus
    from apps.meetings.models import Meeting, MeetingStatus
    from apps.messaging.conversation_models import InboundMessage
    from apps.organizations.models import Membership
    from apps.pipeline.models import Opportunity, StageKind
    from apps.revenue import attribution
    from apps.revenue.models import RECOGNISED_KINDS, Customer, CustomerStatus, RevenueEvent

    built = MetricSet(since=since, until=until)
    add = built.metrics.append

    with tenant_context(organization=organization):
        # --- acquisition -------------------------------------------------
        add(
            Metric(
                key="visitors",
                label="Visitors",
                group=ACQUISITION,
                state=UNAVAILABLE,
                note=NO_VISITOR_DATA,
            )
        )
        add(
            Metric(
                key="signups",
                label="People in this workspace",
                group=ACQUISITION,
                # `TenantOwnedModel` names the reverse accessor
                # `organizations_membership_set`, so the count goes through
                # the model rather than guessing at a related name.
                value=Membership.objects.filter(is_active=True).count(),
            )
        )
        prospects = _window(Lead.objects.all(), "created_at", since, until)
        add(Metric(key="prospects", label="Prospects", group=ACQUISITION, value=prospects.count()))
        add(
            Metric(
                key="qualified_prospects",
                label="Qualified prospects",
                group=ACQUISITION,
                value=prospects.filter(status=LeadStatus.QUALIFIED).count(),
                note="",
            )
        )

        # --- engagement ---------------------------------------------------
        messages = _window(
            Message.objects.filter(status__in=ATTEMPTED_STATUSES), "sent_at", since, until
        )
        add(
            Metric(
                key="messages",
                label="Messages sent",
                group=ENGAGEMENT,
                value=messages.count(),
                # Section 8.8: a diagnostic, and it says so in its own data so
                # a screen cannot promote it by accident.
                state=CAVEATED,
                note=_(
                    "A diagnostic, not a result. Section 8.8 forbids message "
                    "volume leading a screen."
                ),
            )
        )
        replies = _window(InboundMessage.objects.filter(is_human=True), "received_at", since, until)
        add(Metric(key="replies", label="Replies", group=ENGAGEMENT, value=replies.count()))

        classified = replies.exclude(category="")
        if classified.exists():
            add(
                Metric(
                    key="positive_replies",
                    label="Positive replies",
                    group=ENGAGEMENT,
                    value=classified.filter(category__in=["interested", "meeting_request"]).count(),
                    state=CAVEATED,
                    note=_(
                        "Read from each reply by the section 42 classifier, so it "
                        "is an interpretation rather than a count of something "
                        "that happened."
                    )
                    + " "
                    + ngettext(
                        "%(count)d reply has not been classified.",
                        "%(count)d replies have not been classified.",
                        replies.count() - classified.count(),
                    )
                    % {"count": replies.count() - classified.count()},
                )
            )
        else:
            add(
                Metric(
                    key="positive_replies",
                    label="Positive replies",
                    group=ENGAGEMENT,
                    state=UNAVAILABLE,
                    note=_(
                        "No reply has been classified yet, so there is nothing to "
                        "read a sentiment from (section 42)."
                    ),
                )
            )

        # --- sales ---------------------------------------------------------
        meetings = _window(Meeting.objects.all(), "starts_at", since, until)
        add(
            Metric(
                key="meetings",
                label="Meetings booked",
                group=SALES,
                value=meetings.exclude(status=MeetingStatus.CANCELLED).count(),
            )
        )
        held = meetings.filter(status__in=[MeetingStatus.HELD, MeetingStatus.NO_SHOW]).count()
        if held:
            add(
                Metric(
                    key="show_rate",
                    label="Show rate",
                    group=SALES,
                    value=round(meetings.filter(status=MeetingStatus.HELD).count() / held * 100),
                    unit="%",
                )
            )
        else:
            add(
                Metric(
                    key="show_rate",
                    label="Show rate",
                    group=SALES,
                    state=UNAVAILABLE,
                    note=_(
                        "No finished meeting has been marked as held or missed. "
                        "A clock cannot tell the difference (ADR 0022)."
                    ),
                )
            )

        opportunities = _window(Opportunity.objects.all(), "created_at", since, until)
        add(
            Metric(
                key="opportunities",
                label="Opportunities",
                group=SALES,
                value=opportunities.count(),
            )
        )
        add(
            Metric(
                key="qualified_opportunities",
                label="Qualified opportunities",
                group=SALES,
                value=opportunities.filter(qualified_at__isnull=False).count(),
            )
        )
        add(
            Metric(
                key="proposals",
                label="Proposals",
                group=SALES,
                state=UNAVAILABLE,
                note=_(
                    "Stage names belong to you, and nothing in this product "
                    "matches a stage by name (ADR 0021). The pipeline is "
                    "reported stage by stage instead."
                ),
            )
        )
        add(
            Metric(
                key="wins",
                label="Deals won",
                group=SALES,
                value=opportunities.filter(stage__kind=StageKind.WON).count(),
            )
        )

        # --- financial -------------------------------------------------------
        recognised = _window(
            RevenueEvent.objects.filter(kind__in=RECOGNISED_KINDS), "occurred_at", since, until
        )
        add(
            Metric(
                key="revenue",
                label="Money received",
                group=FINANCIAL,
                amounts=[
                    {"currency": row["currency"], "minor": int(row["total"] or 0)}
                    for row in recognised.values("currency")
                    .annotate(total=Sum("amount_minor"))
                    .order_by("currency")
                ],
                unit="money",
            )
        )
        open_deals = Opportunity.objects.filter(closed_at__isnull=True, value_minor__isnull=False)
        unsized = Opportunity.objects.filter(
            closed_at__isnull=True, value_minor__isnull=True
        ).count()
        add(
            Metric(
                key="pipeline",
                label="Pipeline value",
                group=FINANCIAL,
                amounts=[
                    {"currency": row["currency"], "minor": int(row["total"] or 0)}
                    for row in open_deals.values("currency")
                    .annotate(total=Sum("value_minor"))
                    .order_by("currency")
                ],
                unit="money",
                state=CAVEATED,
                note=_("Estimates on open opportunities, not agreements.")
                + " "
                + ngettext(
                    "%(count)d open opportunity carries no figure at all.",
                    "%(count)d open opportunities carry no figure at all.",
                    unsized,
                )
                % {"count": unsized},
            )
        )

        customers = Customer.objects.count()
        spend = attribution.platform_spend(organization=organization, since=since, until=until)
        basis = attribution.CostBasis()
        add(
            Metric(
                key="cac",
                label="Platform spend per customer",
                group=FINANCIAL,
                amounts=(
                    [
                        {"currency": item.currency, "minor": item.minor // customers}
                        for item in spend
                    ]
                    if customers
                    else []
                ),
                unit="money",
                state=CAVEATED if customers else UNAVAILABLE,
                note=(
                    basis.caveat
                    if customers
                    else _("No customers yet, so there is nothing to divide the spend by.")
                ),
            )
        )
        add(
            Metric(
                key="roi",
                label="Return on platform spend",
                group=FINANCIAL,
                value=None,
                state=CAVEATED if customers else UNAVAILABLE,
                note=(
                    basis.caveat
                    if customers
                    else _("No customers yet, so there is nothing to compare spend against.")
                ),
            )
        )
        add(
            Metric(
                key="ltv",
                label="Lifetime value",
                group=FINANCIAL,
                state=UNAVAILABLE,
                note=_(
                    "Lifetime value extrapolates what a customer will be worth. "
                    "This product knows revenue so far, which is a floor because "
                    "most customers have not finished -- reported separately as "
                    "revenue per customer to date."
                ),
            )
        )

        churned, population = _churn_window(since=since, until=until)
        add(
            Metric(
                key="churn",
                label="Churn",
                group=FINANCIAL,
                value=round(churned / population * 100, 1) if population else None,
                unit="%",
                state=MEASURED if population else UNAVAILABLE,
                note=(
                    ""
                    if population
                    else _(
                        "Churn is leavers over customers who could have left. "
                        "Nobody was a customer at the start of this window, so "
                        "there is no denominator -- which is not a churn rate "
                        "of zero."
                    )
                ),
            )
        )
        add(
            Metric(
                key="active_customers",
                label="Customers",
                group=FINANCIAL,
                value=Customer.objects.filter(status=CustomerStatus.ACTIVE).count(),
            )
        )

    return built


def _churn_window(*, since: datetime | None, until: datetime | None) -> tuple[int, int]:
    """Leavers, and the customers who could have left.

    The denominator is customers who already existed when the window opened.
    Somebody who signed and churned inside the same window counts in both,
    but somebody who signed yesterday is not evidence that nobody churns.
    """
    from apps.revenue.models import Customer

    opened = (since or (timezone.now() - timedelta(days=30))).date()
    closed = (until or timezone.now()).date()

    population = Customer.objects.filter(became_customer_on__lte=opened).count()
    churned = Customer.objects.filter(
        churned_on__isnull=False, churned_on__gte=opened, churned_on__lte=closed
    ).count()
    return churned, population


def revenue_per_customer(*, organization: Any) -> list[dict[str, Any]]:
    """Money received so far, divided by customers. **Not LTV.**

    A floor: most customers have not finished, so this understates what they
    will be worth and must not be read as a forecast.
    """
    from apps.revenue.models import RECOGNISED_KINDS, Customer, RevenueEvent

    with tenant_context(organization=organization):
        customers = Customer.objects.count()
        if not customers:
            return []
        return [
            {
                "currency": row["currency"],
                "minor": int(row["total"] or 0) // customers,
            }
            for row in RevenueEvent.objects.filter(kind__in=RECOGNISED_KINDS)
            .values("currency")
            .annotate(total=Sum("amount_minor"))
            .order_by("currency")
        ]


def pipeline_by_stage(*, organization: Any) -> list[dict[str, Any]]:
    """The answer the product gives instead of a `proposals` count.

    Stage names belong to the customer, so the product reports what is in
    each of their stages rather than deciding which one means "proposal".
    """
    from apps.pipeline.models import Opportunity, Pipeline

    with tenant_context(organization=organization):
        pipeline = Pipeline.objects.filter(is_default=True).first()
        if pipeline is None:
            return []
        counts = {
            row["stage_id"]: row
            for row in Opportunity.objects.filter(pipeline=pipeline, closed_at__isnull=True)
            .values("stage_id")
            .annotate(total=Count("pk"), sized=Count("pk", filter=Q(value_minor__isnull=False)))
        }
        return [
            {
                "stage": stage.name,
                "kind": stage.kind,
                "counts_as_qualified": stage.counts_as_qualified,
                "open": int(counts.get(stage.pk, {}).get("total", 0) or 0),
            }
            for stage in pipeline.stages.order_by("position", "pk")
        ]


__all__ = [
    "ACQUISITION",
    "CAVEATED",
    "ENGAGEMENT",
    "FINANCIAL",
    "MEASURED",
    "NO_VISITOR_DATA",
    "SALES",
    "UNAVAILABLE",
    "Metric",
    "MetricSet",
    "collect",
    "pipeline_by_stage",
    "revenue_per_customer",
]
