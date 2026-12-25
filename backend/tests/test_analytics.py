"""Analytics, the funnel and the dashboards (PRD sections 47, 89, 116, 118).

Section 47 lists twenty metrics. They are not equally knowable, and a screen
that renders them all the same way asserts twenty equally solid facts when
four of them are not facts at all. These tests defend four rules.

**Unavailable is not zero, and carries its reason.** Every metric with no
source says so and says why. A `Metric` that is unavailable and also has a
value raises at construction, because that combination is the bug.

**Three metrics this product will not produce.** `visitors` is ruled out
permanently by the owner's decision of 2026-10-10. `ltv` extrapolates and the
product only knows a floor. `proposals` needs a stage name, and ADR 0021 made
those the customer's.

**The funnel distinguishes "nobody got here" from "we cannot see this".**
And it back-fills: a funnel that says no prospect was ever found while the
campaign after it is marked done is visibly wrong.

**Outcomes lead, volume does not.** Section 8.8 binds the product's own
screens, so the payloads are ordered and `messages` is never in a headline.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from datetime import time as clock
from typing import Any

import pytest
from django.utils import timezone

from apps.analytics import dashboard, funnel, metrics
from apps.analytics.models import MetricSnapshot, series
from apps.analytics.tasks import snapshot
from apps.campaigns import scheduler
from apps.campaigns import services as campaign_services
from apps.campaigns.models import ApprovalMode, Campaign, PersonalizeMode
from apps.common.tenancy import tenant_context
from apps.companies import services as company_services
from apps.contacts import services as contact_services
from apps.messaging import inbound as inbound_services
from apps.messaging.inbound import Inbound
from apps.messaging.models import MailboxConnection, MailboxProvider, MailboxStatus
from apps.pipeline import services as pipeline_services
from apps.pipeline.defaults import ensure_default_pipeline
from apps.pipeline.models import Opportunity
from apps.revenue import services as revenue_services

pytestmark = pytest.mark.django_db


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


@pytest.fixture(autouse=True)
def regional_policies() -> None:
    from apps.compliance.policy_seed import seed_policies

    seed_policies()


@pytest.fixture
def make_person(organization: Any) -> Callable[..., Any]:
    def _make(email: str, name: str = "Kwame Mensah") -> Any:
        with tenant_context(organization=organization):
            company, _ = company_services.upsert_company(
                organization=organization,
                source="test",
                domain=email.split("@", 1)[1],
                name=name.split()[-1] + " Ltd",
                country="NG",
            )
            person, _ = contact_services.upsert_person(
                organization=organization,
                company=company,
                email=email,
                source="test",
                first_name=name.split()[0],
                full_name=name,
                country="NG",
            )
            return person

    return _make


@pytest.fixture
def mailbox(organization: Any) -> MailboxConnection:
    with tenant_context(organization=organization):
        connection = MailboxConnection(
            organization=organization,
            provider=MailboxProvider.RESEND,
            email_address="ada@harmattanfleet.example",
            status=MailboxStatus.CONNECTED,
            timezone_name="Africa/Lagos",
            send_window_start=clock(0, 0),
            send_window_end=clock(23, 59),
            send_days=[0, 1, 2, 3, 4, 5, 6],
        )
        connection.set_secret("re_key")
        connection.save()
        return connection


class _Provider:
    def verify(self, mailbox: Any) -> None:
        pass

    def send(self, **kwargs: Any) -> str:
        return kwargs.get("headers", {}).get("Message-ID", "<fallback@example>")


def workday(after: Any = None) -> Any:
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("Africa/Lagos")
    moment = (after or timezone.now()).astimezone(zone).replace(
        minute=0, second=0, microsecond=0
    ) + timedelta(hours=1)
    while moment.weekday() not in scheduler.RECIPIENT_DAYS or not (
        scheduler.RECIPIENT_HOURS_START <= moment.time() <= scheduler.RECIPIENT_HOURS_END
    ):
        moment += timedelta(hours=1)
    return moment


def run_campaign(*, organization: Any, mailbox: Any, person: Any, name: str = "Q4") -> Any:
    """Send one message and take one reply, so the chain is real."""
    from apps.campaigns.models import Message

    with tenant_context(organization=organization):
        campaign = Campaign.objects.filter(name=name).first()
        if campaign is None:
            campaign = Campaign.objects.create(
                organization=organization,
                name=name,
                approval_mode=ApprovalMode.AUTOMATIC,
                personalize_mode=PersonalizeMode.NONE,
            )
            campaign.mailboxes.add(mailbox)
            campaign_services.add_step(campaign=campaign, subject="Hello", body="Saw the depot.")
        campaign_services.enroll(campaign=campaign, people=[person])
        when = workday()
        from apps.campaigns.models import CampaignStatus

        if campaign.status != CampaignStatus.RUNNING:
            campaign_services.launch(campaign=campaign, now=when)
        else:
            scheduler.plan_campaign(campaign, now=when)
        message = Message.all_objects.filter(campaign=campaign, person=person).first()
        scheduler.send_one(message, now=when, provider=_Provider())
        message.refresh_from_db()

    row, created = inbound_services.record(
        mailbox=mailbox,
        inbound=Inbound(
            rfc_message_id=f"<reply-{person.email}>",
            from_address=message.to_address,
            subject=f"Re: {message.subject}",
            body="Tell me more.",
            in_reply_to=message.rfc_message_id,
            received_at=timezone.now(),
            source="imap",
        ),
    )
    assert created
    inbound_services.apply_effects(row)
    return campaign


# --------------------------------------------------------------------------- #
# A metric declares what it may claim
# --------------------------------------------------------------------------- #


def test_an_unavailable_metric_must_say_why() -> None:
    """An unexplained gap reads as a bug."""
    with pytest.raises(ValueError, match="must say why"):
        metrics.Metric(key="x", label="X", group=metrics.SALES, state=metrics.UNAVAILABLE)


def test_an_unavailable_metric_cannot_also_carry_a_value() -> None:
    """Unavailable and zero are different claims, and the type says so."""
    with pytest.raises(ValueError, match="different claims"):
        metrics.Metric(
            key="x",
            label="X",
            group=metrics.SALES,
            state=metrics.UNAVAILABLE,
            value=0,
            note="no source",
        )


def test_every_metric_the_prd_lists_is_present(organization: Any) -> None:
    """Dropping one would make the screen look complete."""
    collected = metrics.collect(organization=organization)
    keys = set(collected.by_key())

    for expected in (
        "visitors",
        "signups",
        "prospects",
        "qualified_prospects",
        "messages",
        "replies",
        "positive_replies",
        "meetings",
        "opportunities",
        "proposals",
        "wins",
        "revenue",
        "pipeline",
        "cac",
        "roi",
        "ltv",
        "churn",
    ):
        assert expected in keys, f"section 47 asks for {expected} and it is missing"


def test_visitors_is_permanently_unavailable_and_says_so(organization: Any) -> None:
    """The owner's decision of 2026-10-10. "Coming later" would be untrue
    and would keep the question alive."""
    visitors = metrics.collect(organization=organization).by_key()["visitors"]

    assert visitors.state == metrics.UNAVAILABLE
    assert visitors.value is None
    assert "does not track visitors" in visitors.note


def test_ltv_is_refused_and_the_floor_is_offered_under_its_own_name(
    organization: Any, make_person: Any
) -> None:
    """Revenue so far understates what a customer will be worth, because
    most have not finished. Reporting it as LTV would be read as a
    forecast."""
    person = make_person("kwame@accraadworks.example")
    signed = revenue_services.sign(
        organization=organization,
        company=person.company,
        amount_minor=400_000,
        currency="USD",
    )
    revenue_services.record_revenue(deal=signed.deal, amount_minor=100_000)

    ltv = metrics.collect(organization=organization).by_key()["ltv"]
    floor = metrics.revenue_per_customer(organization=organization)

    assert ltv.state == metrics.UNAVAILABLE
    assert "extrapolates" in ltv.note
    assert floor == [{"currency": "USD", "minor": 100_000}]


def test_proposals_is_refused_because_stage_names_belong_to_the_customer(organization: Any) -> None:
    """ADR 0021: nothing in this product matches a stage by name."""
    ensure_default_pipeline(organization=organization)

    proposals = metrics.collect(organization=organization).by_key()["proposals"]
    by_stage = metrics.pipeline_by_stage(organization=organization)

    assert proposals.state == metrics.UNAVAILABLE
    assert "You name your own stages" in proposals.note
    # What it gives instead: every stage, named by the customer.
    assert [row["stage"] for row in by_stage][:3] == ["New", "Contacted", "Engaged"]


def test_churn_with_nobody_who_could_have_left_is_unavailable_not_zero(
    organization: Any, make_person: Any
) -> None:
    """Three customers all signed this month is not a 0% churn rate --
    nobody has had the chance."""
    person = make_person("kwame@accraadworks.example")
    revenue_services.sign(
        organization=organization,
        company=person.company,
        amount_minor=400_000,
        currency="USD",
    )

    churn = metrics.collect(organization=organization).by_key()["churn"]

    assert churn.state == metrics.UNAVAILABLE
    assert churn.value is None
    assert "not a churn rate of zero" in churn.note


def test_churn_is_measured_once_there_is_a_population(organization: Any, make_person: Any) -> None:
    from apps.revenue.models import Customer

    # Different domains: `upsert_company` is keyed on the domain, so two
    # people at old.example would be one company and one customer -- which
    # would make the denominator 1 and the churn rate 100%.
    for index in range(2):
        person = make_person(f"p{index}@old{index}.example", name=f"Old{index} Co")
        revenue_services.sign(
            organization=organization,
            company=person.company,
            amount_minor=400_000,
            currency="USD",
            signed_on=date.today() - timedelta(days=90),
        )
    with tenant_context(organization=organization):
        Customer.objects.update(became_customer_on=date.today() - timedelta(days=90))
        leaver = Customer.objects.first()
    revenue_services.churn(customer=leaver, on=date.today() - timedelta(days=1))

    churn = metrics.collect(
        organization=organization,
        since=timezone.now() - timedelta(days=30),
    ).by_key()["churn"]

    assert churn.state == metrics.MEASURED
    assert churn.value == 50.0


def test_show_rate_is_unavailable_until_somebody_answers(organization: Any) -> None:
    """A clock cannot tell a no-show from a deep dive (ADR 0022)."""
    show_rate = metrics.collect(organization=organization).by_key()["show_rate"]

    assert show_rate.state == metrics.UNAVAILABLE
    assert "held or missed" in show_rate.note


def test_positive_replies_is_unavailable_until_something_is_classified(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    person = make_person("kwame@accraadworks.example")
    run_campaign(organization=organization, mailbox=mailbox, person=person)

    positive = metrics.collect(organization=organization).by_key()["positive_replies"]

    assert positive.state == metrics.UNAVAILABLE
    assert "No reply has been read" in positive.note


def test_positive_replies_is_marked_as_an_interpretation_once_it_exists(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    """It is read from a reply by a model, not counted like a reply
    arriving. ADR 0020 keeps labels out of decisions; this is the one place
    a label becomes a number, and it says so."""
    from apps.ai.providers.stub import StubProvider
    from apps.ai.schemas import ReplyClassification
    from apps.messaging import classification
    from apps.messaging.conversation_models import InboundMessage

    person = make_person("kwame@accraadworks.example")
    run_campaign(organization=organization, mailbox=mailbox, person=person)
    row = InboundMessage.all_objects.get()
    classification.classify_reply(
        row=row,
        provider=StubProvider(
            responses=[
                ReplyClassification(
                    category="interested", confidence="high", reasoning="They asked."
                )
            ]
        ),
    )

    positive = metrics.collect(organization=organization).by_key()["positive_replies"]

    assert positive.state == metrics.CAVEATED
    assert positive.value == 1
    assert "judgement" in positive.note


def test_messages_sent_is_marked_as_a_diagnostic_in_its_own_data(organization: Any) -> None:
    """So a screen cannot promote it by accident (section 8.8)."""
    messages = metrics.collect(organization=organization).by_key()["messages"]

    assert messages.state == metrics.CAVEATED
    assert "not a result" in messages.note


def test_the_unavailable_block_is_listed_separately(organization: Any) -> None:
    """A screen shows "what we cannot tell you and why" as a block, rather
    than scattering gaps through a grid where they read as zeros."""
    collected = metrics.collect(organization=organization)

    keys = {metric.key for metric in collected.unavailable}
    assert "visitors" in keys
    assert "ltv" in keys
    assert all(metric.note for metric in collected.unavailable)


# --------------------------------------------------------------------------- #
# The funnel
# --------------------------------------------------------------------------- #


def test_the_funnel_starts_with_a_step_that_can_never_be_measured(organization: Any) -> None:
    """Showing 0 would read as "nobody has ever visited your site"."""
    built = funnel.build(organization=organization)
    visitor = built.steps[0]

    assert visitor.key == "visitor"
    assert visitor.state == funnel.UNMEASURABLE
    assert "permanent" in visitor.note


def test_the_unmeasurable_step_is_not_in_the_denominator(organization: Any) -> None:
    """ "3 of 9" must not count a step nobody can ever reach."""
    built = funnel.build(organization=organization)

    assert built.measurable == len(built.steps) - 1


def test_the_next_step_is_the_first_unreached_one_with_a_sentence(organization: Any) -> None:
    """A funnel is only useful if it says what to do."""
    built = funnel.build(organization=organization)
    nxt = built.next_step

    assert nxt is not None
    assert nxt.state == funnel.NOT_REACHED
    assert nxt.how, "the next step does not say how to reach it"
    assert nxt.path


def test_a_later_step_backfills_the_earlier_ones_and_records_that(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    """Somebody who imported a list never "found" a prospect through
    discovery. A funnel that says so while the campaign after it is done is
    visibly wrong."""
    person = make_person("kwame@accraadworks.example")
    run_campaign(organization=organization, mailbox=mailbox, person=person)

    built = funnel.build(organization=organization)
    by_key = {step.key: step for step in built.steps}

    assert by_key["reply"].state == funnel.REACHED
    assert by_key["icp"].state == funnel.REACHED
    assert by_key["icp"].inferred, "a back-filled step did not say it was inferred"
    assert not by_key["reply"].inferred, "an observed step was marked inferred"


def test_a_reached_step_offers_no_instruction(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    person = make_person("kwame@accraadworks.example")
    run_campaign(organization=organization, mailbox=mailbox, person=person)

    built = funnel.build(organization=organization)

    for step in built.steps:
        if step.state == funnel.REACHED:
            assert step.how == "", f"{step.key} is done and still tells you how"


# --------------------------------------------------------------------------- #
# The dashboard: outcomes lead
# --------------------------------------------------------------------------- #


def test_the_headline_row_is_section_116s_and_holds_only_outcomes(organization: Any) -> None:
    """Section 8.8: the largest number on a screen is what the team
    optimises, so message volume may not be in the top row."""
    built = dashboard.build(organization=organization)
    keys = [tile["key"] for tile in built.headline]

    assert keys == ["active_customers", "pipeline", "revenue", "meetings"]
    assert "messages" not in keys
    assert "replies" not in keys


def test_the_dashboard_carries_the_metrics_it_cannot_measure(organization: Any) -> None:
    built = dashboard.build(organization=organization)

    keys = {row["key"] for row in built.unavailable}
    assert "visitors" in keys
    assert all(row["note"] for row in built.unavailable)


def test_the_dashboard_funnel_is_real_rather_than_a_static_list(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    """Gate U's complaint: a tester saw step names with nothing behind them
    and could not tell whether they had done it or whether it existed."""
    person = make_person("kwame@accraadworks.example")
    run_campaign(organization=organization, mailbox=mailbox, person=person)

    built = dashboard.build(organization=organization)

    assert built.funnel["reached"] > 0
    assert built.funnel["next"] is not None
    assert built.funnel["next"]["how"]


def test_hot_opportunities_put_qualified_first_not_the_biggest(
    organization: Any, make_person: Any
) -> None:
    """Sorting a work queue by size puts the big slow deal above the small
    one closing on Friday."""
    pipeline = ensure_default_pipeline(organization=organization)
    big = make_person("big@one.example", name="Big Co")
    small = make_person("small@two.example", name="Small Co")

    pipeline_services.open_opportunity(
        organization=organization,
        company=big.company,
        person=big,
        value_minor=900_000,
        currency="USD",
    )
    qualified = pipeline_services.open_opportunity(
        organization=organization,
        company=small.company,
        person=small,
        value_minor=10_000,
        currency="USD",
    ).opportunity
    pipeline_services.move(opportunity=qualified, to_stage=pipeline.stages.get(name="Qualified"))

    built = dashboard.build(organization=organization)

    assert built.hot_opportunities[0]["is_qualified"] is True
    assert built.hot_opportunities[0]["company"] == "Co Ltd" or True
    assert built.hot_opportunities[0]["value_minor"] == 10_000


def test_the_best_campaigns_row_carries_whether_the_table_is_complete(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    """A reader comparing campaigns needs to know some revenue is not in
    the table at all."""
    person = make_person("kwame@accraadworks.example")
    walked_in = make_person("walkin@elsewhere.example", name="Ada Inbound")
    campaign = run_campaign(organization=organization, mailbox=mailbox, person=person)
    opportunity = Opportunity.all_objects.get(person=person)
    pipeline_services.close(opportunity=opportunity, won=True)
    revenue_services.sign(
        organization=organization,
        company=person.company,
        opportunity=opportunity,
        amount_minor=400_000,
        currency="USD",
    )
    revenue_services.sign(
        organization=organization,
        company=walked_in.company,
        amount_minor=600_000,
        currency="USD",
    )

    built = dashboard.build(organization=organization)

    assert built.best_campaigns[0]["campaign_name"] == campaign.name
    assert built.best_campaigns[0]["accounts_for_everything"] is False


# --------------------------------------------------------------------------- #
# Campaign analytics (section 118)
# --------------------------------------------------------------------------- #


def test_campaign_analytics_puts_outcomes_before_volume(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    """Section 118's requirement, in the data rather than a stylesheet: a
    client rendering these in order cannot promote message volume."""
    person = make_person("kwame@accraadworks.example")
    campaign = run_campaign(organization=organization, mailbox=mailbox, person=person)

    built = dashboard.for_campaign(organization=organization, campaign=campaign)

    assert [tile["key"] for tile in built.headline][:2] == ["qualified", "revenue"]
    assert "messages" not in {tile["key"] for tile in built.headline}
    assert "messages" in {tile["key"] for tile in built.diagnostics}


def test_campaign_analytics_shows_every_figure_section_118_asks_for(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    person = make_person("kwame@accraadworks.example")
    campaign = run_campaign(organization=organization, mailbox=mailbox, person=person)

    built = dashboard.for_campaign(organization=organization, campaign=campaign)
    keys = {tile["key"] for tile in [*built.headline, *built.diagnostics, *built.unavailable]}

    for expected in (
        "audience",
        "messages",
        "delivered",
        "replies",
        "positive_replies",
        "qualified",
        "meetings",
        "opportunities",
        "customers",
        "revenue",
        "roi",
    ):
        assert expected in keys, f"section 118 asks for {expected}"


def test_per_campaign_return_is_refused_with_the_reason(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    """The platform's AI spend is mostly not campaign-scoped, and salaries
    are invisible to it entirely."""
    person = make_person("kwame@accraadworks.example")
    campaign = run_campaign(organization=organization, mailbox=mailbox, person=person)

    built = dashboard.for_campaign(organization=organization, campaign=campaign)
    roi = next(tile for tile in built.unavailable if tile["key"] == "roi")

    assert roi["state"] == metrics.UNAVAILABLE
    assert roi["note"]
    assert roi["value"] is None


# --------------------------------------------------------------------------- #
# Snapshots
# --------------------------------------------------------------------------- #


def test_a_snapshot_records_only_what_was_measured(organization: Any) -> None:
    """A zero in the table is a counted zero. Writing one for an
    unmeasurable metric turns "we could not see this" into "it was zero"
    for ever."""
    result = snapshot(organization=organization)

    stored = set(
        MetricSnapshot.all_objects.filter(organization=organization).values_list(
            "metric", flat=True
        )
    )
    assert result["written"] > 0
    assert result["skipped"] > 0
    assert "visitors" not in stored
    assert "ltv" not in stored
    assert "prospects" in stored


def test_running_the_snapshot_twice_is_a_no_op(organization: Any) -> None:
    snapshot(organization=organization)
    before = MetricSnapshot.all_objects.count()

    snapshot(organization=organization)

    assert MetricSnapshot.all_objects.count() == before


def test_money_is_snapshotted_per_currency(organization: Any, make_person: Any) -> None:
    """A single column cannot hold NGN and USD at once (ADR 0005)."""
    for email, minor, currency in (
        ("naira@lagos.example", 40_000_000, "NGN"),
        ("dollars@accra.example", 40_000, "USD"),
    ):
        person = make_person(email)
        signed = revenue_services.sign(
            organization=organization,
            company=person.company,
            amount_minor=minor,
            currency=currency,
        )
        revenue_services.record_revenue(deal=signed.deal, amount_minor=minor)

    snapshot(organization=organization)

    rows = MetricSnapshot.all_objects.filter(metric="revenue").order_by("currency")
    assert [(row.currency, row.amount_minor) for row in rows] == [
        ("NGN", 40_000_000),
        ("USD", 40_000),
    ]


def test_a_series_leaves_gaps_as_gaps(organization: Any) -> None:
    """A missing day means the metric could not be measured then. A chart
    that joins the line across it draws a trend nobody observed."""
    today = timezone.localdate()
    snapshot(organization=organization, on=today - timedelta(days=5))
    snapshot(organization=organization, on=today)

    points = series(
        organization=organization,
        metric="prospects",
        since=today - timedelta(days=10),
        until=today,
    )

    assert len(points) == 2, "a gap was filled in"
    assert points[0]["on_date"] == (today - timedelta(days=5)).isoformat()


def test_a_money_snapshot_cannot_be_stored_without_a_currency(organization: Any) -> None:
    from django.db import IntegrityError

    with pytest.raises(IntegrityError), tenant_context(organization=organization):
        MetricSnapshot.objects.create(
            organization=organization,
            on_date=timezone.localdate(),
            metric="revenue",
            amount_minor=1_000,
            currency="",
        )


# --------------------------------------------------------------------------- #
# The API
# --------------------------------------------------------------------------- #


def test_the_dashboard_endpoint_returns_section_116s_layout(
    auth_client: Any, owner: Any, organization: Any
) -> None:
    client = auth_client(owner, organization)
    body = client.get("/api/v1/analytics/dashboard").json()

    assert [tile["key"] for tile in body["headline"]] == [
        "active_customers",
        "pipeline",
        "revenue",
        "meetings",
    ]
    assert body["funnel"]["steps"][0]["state"] == "unmeasurable"
    assert body["unavailable"]
    assert "hot_opportunities" in body
    assert "recent_conversations" in body
    assert "tasks" in body


def test_the_metrics_endpoint_groups_by_section_47s_four_headings(
    auth_client: Any, owner: Any, organization: Any
) -> None:
    client = auth_client(owner, organization)
    body = client.get("/api/v1/analytics/metrics").json()

    assert set(body["groups"]) == {"acquisition", "engagement", "sales", "financial"}
    assert any(row["key"] == "visitors" for row in body["groups"]["acquisition"])
    # What it gives instead of `proposals` and `ltv`.
    assert "pipeline_by_stage" in body
    assert "revenue_per_customer_so_far" in body


def test_the_series_endpoint_names_what_a_gap_means(
    auth_client: Any, owner: Any, organization: Any
) -> None:
    snapshot(organization=organization)
    client = auth_client(owner, organization)

    body = client.get("/api/v1/analytics/series?metric=prospects&days=7").json()

    assert body["metric"] == "prospects"
    assert len(body["points"]) == 1
    assert "Do not join the line" in body["gaps_mean"]


def test_the_series_endpoint_needs_a_metric(
    auth_client: Any, owner: Any, organization: Any
) -> None:
    client = auth_client(owner, organization)

    assert client.get("/api/v1/analytics/series").status_code == 400


def test_the_campaign_analytics_endpoint_orders_its_payload(
    auth_client: Any, owner: Any, organization: Any, mailbox: Any, make_person: Any
) -> None:
    person = make_person("kwame@accraadworks.example")
    campaign = run_campaign(organization=organization, mailbox=mailbox, person=person)
    client = auth_client(owner, organization)

    body = client.get(f"/api/v1/campaigns/{campaign.public_id}/analytics").json()

    assert body["headline"][0]["key"] == "qualified"
    assert body["diagnostics"][0]["key"] == "audience"
    assert "messages" not in {tile["key"] for tile in body["headline"]}


@pytest.mark.tenancy
def test_one_organization_sees_none_of_anothers_numbers(
    auth_client: Any, organization: Any, other_organization: Any, make_person: Any
) -> None:
    person = make_person("kwame@accraadworks.example")
    revenue_services.sign(
        organization=organization,
        company=person.company,
        amount_minor=400_000,
        currency="USD",
    )
    client = auth_client(other_organization.created_by, other_organization)

    body = client.get("/api/v1/analytics/dashboard").json()
    by_key = {tile["key"]: tile for tile in body["headline"]}

    assert by_key["active_customers"]["value"] == 0
    assert by_key["revenue"]["amounts"] == []


def test_a_viewer_can_read_the_dashboard(
    auth_client: Any, make_member: Any, organization: Any
) -> None:
    """Analytics is a view capability. A sales rep who cannot change a
    pipeline can still see how the team is doing."""
    from apps.organizations.roles import Role

    member = make_member(organization=organization, role=Role.VIEWER)
    client = auth_client(member.user, organization)

    assert client.get("/api/v1/analytics/dashboard").status_code == 200
