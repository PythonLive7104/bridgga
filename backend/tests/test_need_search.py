"""Finding people with a need: what may be shown, and what it may cost."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.ai.models import AIJob
from apps.ai.providers.base import AIProviderError, TokenUsage
from apps.ai.providers.stub import StubProvider
from apps.ai.schemas import NeedLead, NeedLeads
from apps.billing.models import Plan, PlanTier, Subscription, SubscriptionStatus
from apps.common.tenancy import tenant_context
from apps.intelligence.fetcher import FetchResult
from apps.leads import needs
from apps.leads.models import NeedKind, NeedSearchStatus

OFFER = "I sell software that reads supplier invoices into a spreadsheet."
QUOTE = "process supplier invoices and prepare payments"


def lead(url: str, **changes) -> dict:
    values = {
        "who": "Acme",
        "place": "Lagos",
        "need": "Types invoices by hand",
        "quote": QUOTE,
        "date_posted": "",
        "closing_date": "",
        "url": url,
        "how_to_reach": "Apply form",
        "message": "I saw your advert. May I show you?",
    }
    return {**values, **changes}


@pytest.fixture
def pages(monkeypatch):
    bodies: dict[str, tuple[int, str]] = {}

    def fake(url, **kwargs):
        status, body = bodies[url]
        return FetchResult(url, url, status, "text/html", body, 1.0)

    monkeypatch.setattr(needs, "fetch_url", fake)
    return bodies


def check(leads, *, kind=NeedKind.CUSTOMERS, seen=None):
    return needs.verify(leads, offer=OFFER, kind=kind, seen=seen or set())


def test_a_quote_on_the_page_is_confirmed(pages) -> None:
    pages["https://a.example/job"] = (200, f"<p>Duties: {QUOTE.title()}.</p>")

    kept, dropped = check([lead("https://a.example/job")])

    assert dropped == 0
    assert kept[0]["checked"] is True


def test_closed_old_repeated_and_unsafe_leads_are_dropped(pages) -> None:
    today = timezone.now().date()

    kept, dropped = check(
        [
            lead("https://a.example/closed", closing_date=str(today - timedelta(days=1))),
            lead("https://a.example/old", date_posted=str(today - timedelta(days=90))),
            lead("https://a.example/seen"),
            lead("javascript:alert(1)"),
        ],
        seen={"https://a.example/seen"},
    )

    assert kept == []
    assert dropped == 4


def test_a_quote_missing_from_a_readable_page_is_dropped(pages) -> None:
    pages["https://a.example/job"] = (200, "<p>" + "Something else entirely. " * 100 + "</p>")

    assert check([lead("https://a.example/job")]) == ([], 1)


@pytest.mark.parametrize(
    ("url", "page"),
    [
        ("https://www.reddit.com/r/x/1", None),
        ("https://a.example/blocked", (403, "no")),
        ("https://a.example/shell", (200, "<div id=app></div>")),
    ],
)
def test_an_unreadable_page_is_kept_and_marked(pages, url, page) -> None:
    if page:
        pages[url] = page

    kept, _ = check([lead(url)])

    assert kept[0]["checked"] is False


def test_a_draft_claiming_what_the_seller_never_said_is_removed() -> None:
    assert needs.safe_message("We cut your costs by 40%. Interested?", offer=OFFER) == ""
    assert needs.safe_message("May I show you?", offer=OFFER) == "May I show you?"


def test_freelance_leads_carry_no_draft(pages) -> None:
    pages["https://a.example/job"] = (200, QUOTE)

    kept, _ = check([lead("https://a.example/job")], kind=NeedKind.GIGS)

    assert kept[0]["message"] == ""


def subscribe(organization, tier=PlanTier.STARTER, status=SubscriptionStatus.ACTIVE) -> None:
    plan, _ = Plan.objects.get_or_create(tier=tier, defaults={"name": tier})
    with tenant_context(organization=organization):
        Subscription.objects.update_or_create(
            organization=organization, defaults={"plan": plan, "status": status}
        )


@pytest.fixture
def organization(organization):
    """These searches are a paid feature."""
    subscribe(organization)
    return organization


@pytest.mark.parametrize(
    ("tier", "status"),
    [
        (PlanTier.FREE, SubscriptionStatus.ACTIVE),
        (PlanTier.STARTER, SubscriptionStatus.TRIALING),
        (PlanTier.STARTER, SubscriptionStatus.CANCELED),
    ],
)
def test_only_a_paying_workspace_can_search(db, organization, tier, status) -> None:
    subscribe(organization, tier, status)

    with pytest.raises(needs.NeedSearchRefused):
        start(organization)


def start(organization, **changes):
    values = {"kind": NeedKind.CUSTOMERS, "offer": OFFER, "place": "Nigeria", "user": None}
    return needs.create(organization=organization, **{**values, **changes})


def test_a_search_stores_what_passed_and_bills_the_searches(db, organization, pages) -> None:
    pages["https://a.example/job"] = (200, QUOTE)
    provider = StubProvider(
        responses=[NeedLeads(leads=[NeedLead(**lead("https://a.example/job"))])],
        usage=TokenUsage(input_tokens=1000, output_tokens=100, web_searches=3),
    )

    record = start(organization)
    needs.run(organization=organization, record=record, provider=provider)

    assert record.status == NeedSearchStatus.COMPLETED
    assert [r["who"] for r in record.results] == ["Acme"]
    assert provider.calls[0].web_searches == 6
    with tenant_context(organization=organization):
        assert AIJob.objects.get(feature="need_finder").cost_micro_usd >= 30_000


def test_a_provider_failure_is_recorded_without_its_internals(db, organization) -> None:
    record = start(organization)
    needs.run(
        organization=organization,
        record=record,
        provider=StubProvider(responses=[AIProviderError("secret internal detail")]),
    )

    assert record.status == NeedSearchStatus.FAILED
    assert "secret" not in record.error_message


def test_the_daily_limit_is_enforced(db, organization, settings) -> None:
    settings.NEED_SEARCH_DAILY_LIMITS = {"starter": 1}
    start(organization)

    with pytest.raises(needs.NeedSearchRefused):
        start(organization)


def test_the_monthly_allowance_comes_from_the_plan(db, organization, settings) -> None:
    settings.NEED_SEARCH_DAILY_LIMITS = {"starter": 100, "growth": 100}
    settings.NEED_SEARCH_MONTHLY_LIMITS = {"starter": 1, "growth": 3}
    first = start(organization)

    with pytest.raises(needs.NeedSearchRefused):
        start(organization)

    subscribe(organization, PlanTier.GROWTH)
    assert needs.status(organization)["month_left"] == 2
    subscribe(organization)
    first.status = NeedSearchStatus.FAILED
    with tenant_context(organization=organization):
        first.save()
    assert needs.status(organization)["month_left"] == 1


def test_every_plan_can_use_its_month_within_thirty_days(settings) -> None:
    for tier, monthly in settings.NEED_SEARCH_MONTHLY_LIMITS.items():
        assert settings.NEED_SEARCH_DAILY_LIMITS[tier] * 30 >= monthly, tier


def test_a_vague_offer_is_refused_before_any_spend(db, organization) -> None:
    with pytest.raises(needs.NeedSearchRefused):
        start(organization, offer="software")
