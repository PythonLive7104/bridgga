"""The dashboard and campaign analytics (PRD sections 116, 118 and 8.8).

Section 116 fixes the dashboard's layout and section 118 fixes the campaign
view's, and both are really one instruction: **qualified opportunities and
revenue lead; message volume does not.**

Section 8.8 is explicit that this binds the product's own screens, and about
why: *"the largest number on a screen is what the user optimizes"*. A campaign
view whose biggest figure is 4,210 messages sent trains a team to send more
mail, whatever else is on the page.

So both payloads here are **ordered**, and the order is part of the contract.
``headline`` comes first and holds outcomes. ``diagnostics`` comes second and
holds volume, delivery and open rates -- the numbers you need to debug a
campaign and must not optimise for. A client that renders them in order
cannot get the hierarchy wrong, and a client that reorders them has to do it
deliberately.

## An unavailable metric is in the payload, not missing from it

Dropping it would make the screen look complete. Each one carries its reason
(``metrics.Metric``), and the dashboard groups them so a screen can show
"what we cannot tell you, and why" as a block rather than scattering blanks
through a grid of numbers where they read as zeros.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from django.utils.translation import gettext as _

from apps.analytics import funnel as funnel_module
from apps.analytics import metrics as metrics_module
from apps.common.tenancy import tenant_context


@dataclass
class Dashboard:
    """Section 116's layout, as data.

    The three tiers are the section's own: top, middle, bottom. Keeping them
    as separate fields rather than one flat list is what stops a redesign
    quietly promoting a diagnostic into the top row.
    """

    #: Section 116's top row, in its order: customers, pipeline, revenue,
    #: meetings. Outcomes only.
    headline: list[dict[str, Any]] = field(default_factory=list)
    funnel: dict[str, Any] = field(default_factory=dict)
    best_campaigns: list[dict[str, Any]] = field(default_factory=list)
    hot_opportunities: list[dict[str, Any]] = field(default_factory=list)
    recent_conversations: list[dict[str, Any]] = field(default_factory=list)
    tasks: list[dict[str, Any]] = field(default_factory=list)
    #: Every metric that has no source, with its reason. Shown as a block.
    unavailable: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "headline": self.headline,
            "funnel": self.funnel,
            "best_campaigns": self.best_campaigns,
            "hot_opportunities": self.hot_opportunities,
            "recent_conversations": self.recent_conversations,
            "tasks": self.tasks,
            "unavailable": self.unavailable,
        }


#: Section 116's top row, in its order. Outcomes, and nothing else.
HEADLINE_KEYS = ("active_customers", "pipeline", "revenue", "meetings")


def build(
    *, organization: Any, since: datetime | None = None, until: datetime | None = None
) -> Dashboard:
    """Everything section 116 asks for, in one request."""
    from apps.messaging.conversation_models import Conversation
    from apps.pipeline.models import Opportunity, Task
    from apps.revenue import attribution

    collected = metrics_module.collect(organization=organization, since=since, until=until)
    by_key = collected.by_key()

    built = Dashboard()
    built.headline = [by_key[key].as_dict() for key in HEADLINE_KEYS if key in by_key]
    built.funnel = funnel_module.build(organization=organization).as_dict()
    built.unavailable = [metric.as_dict() for metric in collected.unavailable]

    report = attribution.report(organization=organization, since=since, until=until)
    built.best_campaigns = [
        {
            **row.as_dict(),
            # Carried onto every campaign row, because a reader comparing
            # them needs to know the table does not account for everything.
            "accounts_for_everything": report.accounts_for_everything,
        }
        for row in report.campaigns[:5]
    ]

    with tenant_context(organization=organization):
        built.hot_opportunities = [
            {
                "id": str(row.public_id),
                "title": row.title,
                "company": row.company.name,
                "stage": row.stage.name,
                "is_qualified": row.stage.counts_as_qualified,
                "value_minor": row.value_minor,
                "currency": row.currency,
                "last_activity_at": row.last_activity_at,
            }
            # Qualified first, then most recently touched. Not by value:
            # sorting a work queue by size puts the big slow deal above the
            # small one closing on Friday.
            for row in Opportunity.objects.filter(closed_at__isnull=True)
            .select_related("company", "stage")
            .order_by("-stage__counts_as_qualified", "-last_activity_at")[:5]
        ]

        built.recent_conversations = [
            {
                "id": str(row.public_id),
                "person": row.person.full_name or row.person.email,
                "company": getattr(row.company, "name", None),
                "state": row.state,
                "category": row.latest_category,
                "last_inbound_at": row.last_inbound_at,
            }
            for row in Conversation.objects.filter(last_inbound_at__isnull=False)
            .select_related("person", "company")
            .order_by("-last_inbound_at")[:5]
        ]

        built.tasks = [
            {
                "id": str(row.public_id),
                "title": row.title,
                "due_on": row.due_on,
                "is_overdue": row.is_overdue,
                "opportunity": getattr(row.opportunity, "title", None),
            }
            for row in Task.objects.filter(done_at__isnull=True).select_related("opportunity")[:8]
        ]

    return built


# --------------------------------------------------------------------------- #
# Campaign analytics (section 118)
# --------------------------------------------------------------------------- #


@dataclass
class CampaignAnalytics:
    """Section 118's view of one campaign, with the hierarchy built in.

    ``headline`` before ``diagnostics`` is the section's requirement that
    qualified opportunities and revenue take visual priority. The split is in
    the data so a client cannot get it wrong by accident.
    """

    campaign_id: str = ""
    campaign_name: str = ""
    headline: list[dict[str, Any]] = field(default_factory=list)
    diagnostics: list[dict[str, Any]] = field(default_factory=list)
    unavailable: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "campaign_id": self.campaign_id,
            "campaign_name": self.campaign_name,
            # Order is the contract. A client rendering these in sequence
            # cannot promote message volume above revenue.
            "headline": self.headline,
            "diagnostics": self.diagnostics,
            "unavailable": self.unavailable,
        }


def _tile(
    key: str,
    label: str,
    *,
    value: Any = None,
    amounts: Any = None,
    note: str = "",
    state: str = metrics_module.MEASURED,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "value": value,
        "amounts": amounts or [],
        "state": state,
        "note": str(note),
    }


def for_campaign(*, organization: Any, campaign: Any) -> CampaignAnalytics:
    """Section 118's eleven figures for one campaign, ordered by what matters.

    Audience, messages sent and delivery are all in there -- they are what
    you need to debug a campaign that is not working. They are in
    ``diagnostics``, below revenue and qualified opportunities, because
    section 8.8 says the biggest number on the screen is the one the team
    will chase.
    """
    from apps.campaigns.models import ATTEMPTED_STATUSES, Enrollment, Message
    from apps.meetings.models import Meeting, MeetingStatus
    from apps.messaging.conversation_models import InboundMessage
    from apps.messaging.event_models import EventType, MessageEvent
    from apps.pipeline.models import Opportunity
    from apps.revenue import attribution

    built = CampaignAnalytics(campaign_id=str(campaign.public_id), campaign_name=campaign.name)

    with tenant_context(organization=organization):
        enrolled = Enrollment.objects.filter(campaign=campaign)
        messages = Message.objects.filter(campaign=campaign)
        attempted = messages.filter(status__in=ATTEMPTED_STATUSES)
        # Counted from provider delivery events, not from a message status:
        # `sent` means the provider accepted it, and delivery is a separate
        # fact that arrives later by webhook (3.7).
        delivered = (
            MessageEvent.objects.filter(message__campaign=campaign, event_type=EventType.DELIVERED)
            .values("message_id")
            .distinct()
            .count()
        )
        people = set(enrolled.values_list("person_id", flat=True))

        replies = InboundMessage.objects.filter(is_human=True, person_id__in=people)
        classified = replies.exclude(category="")
        opportunities = Opportunity.objects.filter(campaign=campaign)
        meetings = Meeting.objects.filter(campaign=campaign).exclude(status=MeetingStatus.CANCELLED)

        report = attribution.report(organization=organization)
        money = next(
            (row for row in report.campaigns if row.campaign_id == str(campaign.public_id)),
            None,
        )

        # --- what the campaign produced (section 118's priority) ----------
        built.headline = [
            _tile(
                "qualified",
                "Qualified opportunities",
                value=opportunities.filter(qualified_at__isnull=False).count(),
            ),
            _tile(
                "revenue",
                "Money received",
                amounts=[item.as_dict() for item in (money.recognised if money else [])],
            ),
            _tile(
                "customers",
                "Customers",
                value=money.customers if money else 0,
            ),
            _tile(
                "meetings",
                "Meetings booked",
                value=meetings.count(),
            ),
            _tile(
                "opportunities",
                "Opportunities",
                value=opportunities.count(),
            ),
        ]

        # --- what it did, which is how you debug it -----------------------
        built.diagnostics = [
            _tile("audience", "Audience", value=enrolled.count()),
            _tile(
                "messages",
                "Messages sent",
                value=attempted.count(),
                state=metrics_module.CAVEATED,
                note=_("A diagnostic. Section 8.8 forbids it leading a screen."),
            ),
            _tile(
                "delivered",
                "Delivered",
                value=delivered,
                state=metrics_module.CAVEATED if delivered else metrics_module.UNAVAILABLE,
                note=(
                    _("Counted from provider delivery events.")
                    if delivered
                    else _("No delivery event has arrived for this campaign yet.")
                ),
            ),
            _tile("replies", "Replies", value=replies.count()),
        ]

        if classified.exists():
            built.diagnostics.append(
                _tile(
                    "positive_replies",
                    "Positive replies",
                    value=classified.filter(category__in=["interested", "meeting_request"]).count(),
                    state=metrics_module.CAVEATED,
                    note=_("Read by the section 42 classifier: an interpretation."),
                )
            )
        else:
            built.unavailable.append(
                _tile(
                    "positive_replies",
                    "Positive replies",
                    state=metrics_module.UNAVAILABLE,
                    note=_("No reply from this campaign has been classified yet."),
                )
            )

        if money is None:
            built.unavailable.append(
                _tile(
                    "roi",
                    "Return",
                    state=metrics_module.UNAVAILABLE,
                    note=_(
                        "No revenue has been attributed to this campaign, so there "
                        "is nothing to divide. That is not a return of zero."
                    ),
                )
            )
        else:
            built.unavailable.append(
                _tile(
                    "roi",
                    "Return",
                    state=metrics_module.UNAVAILABLE,
                    note=_(
                        "Per-campaign cost is not something this platform can see: "
                        "its AI spend is mostly not campaign-scoped, and salaries "
                        "and advertising are invisible to it entirely. "
                        "Organisation-wide return is on the revenue page, with its "
                        "own caveat."
                    ),
                )
            )

    return built


__all__ = [
    "HEADLINE_KEYS",
    "CampaignAnalytics",
    "Dashboard",
    "build",
    "for_campaign",
]
