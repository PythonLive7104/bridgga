"""What actually happened, counted (PRD section 48).

Every number here is a count of rows in the customer's own workspace. Nothing is
estimated, and nothing is compared with a market. The advisor's findings are
rules over these figures, so this module is where its honesty is decided:
a figure that cannot be counted is absent, not zero.
"""

from __future__ import annotations

from typing import Any

from apps.common.tenancy import tenant_context

POSITIVE = ("interested", "meeting_request")
DECLINED = ("not_interested", "wrong_person")
HOSTILE = ("unsubscribe", "angry", "spam")


def gather(*, organization: Any) -> dict[str, Any]:
    from apps.campaigns.models import ATTEMPTED_STATUSES, Campaign, Message
    from apps.companies.models import LeadSignal
    from apps.intelligence.models import ICP
    from apps.leads.models import Lead
    from apps.meetings.models import Meeting, MeetingStatus
    from apps.messaging.conversation_models import InboundMessage
    from apps.messaging.event_models import EventType, MessageEvent
    from apps.pipeline.models import Opportunity, StageKind
    from apps.revenue.models import Customer

    with tenant_context(organization=organization):
        leads = Lead.objects.all()
        lead_count = leads.count()
        reachable = leads.filter(person__email__gt="").count()
        company_ids = set(leads.values_list("company_id", flat=True))
        with_signal = (
            LeadSignal.all_objects.filter(organization=organization, company_id__in=company_ids)
            .active()
            .values("company_id")
            .distinct()
            .count()
            if company_ids
            else 0
        )

        sent = Message.objects.filter(status__in=ATTEMPTED_STATUSES).count()
        bounced = (
            MessageEvent.objects.filter(event_type=EventType.BOUNCED)
            .values("message_id")
            .distinct()
            .count()
        )

        replies = InboundMessage.objects.filter(is_human=True)
        reply_count = replies.count()
        by_category: dict[str, int] = {}
        for category in replies.exclude(category="").values_list("category", flat=True):
            by_category[category] = by_category.get(category, 0) + 1
        classified = sum(by_category.values())

        meetings = Meeting.objects.exclude(status=MeetingStatus.CANCELLED)

        return {
            "icps": ICP.objects.count(),
            "campaigns": Campaign.objects.count(),
            "prospects": lead_count,
            "prospects_with_email": reachable,
            "companies": len(company_ids),
            "companies_with_signal": with_signal,
            "sent": sent,
            "bounced": bounced,
            "replies": reply_count,
            "replies_classified": classified,
            "reply_categories": by_category,
            "positive_replies": sum(by_category.get(c, 0) for c in POSITIVE),
            "declined_replies": sum(by_category.get(c, 0) for c in DECLINED),
            "hostile_replies": sum(by_category.get(c, 0) for c in HOSTILE),
            "objections": by_category.get("objection", 0),
            "meetings": meetings.count(),
            "meetings_held": meetings.filter(status=MeetingStatus.HELD).count(),
            "meetings_no_show": meetings.filter(status=MeetingStatus.NO_SHOW).count(),
            "opportunities": Opportunity.objects.count(),
            "deals_won": Opportunity.objects.filter(stage__kind=StageKind.WON).count(),
            "customers": Customer.objects.count(),
        }
