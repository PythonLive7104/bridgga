"""A campaign drafted from one sentence (PRD section 37).

Section 37 asks the planner to generate "target companies" and "decision
makers". **It must not**, and most of this file is about that.

A model asked for target companies produces eight plausible names and a
contact at each, instantly and confidently, from training data. Some have been
acquired, some renamed, some never existed, and none of them is in the
customer's workspace. The output looks exactly like research, which is why
somebody would email them.

So the plan can only express *filters*, the audience number is a `COUNT`
against the customer's own records, and `verify()` rejects any plan whose
prose contains something resembling a company or an address. The prompt also
says not to, but a prompt is a request.

The second theme is that nothing is created live. Section 37's last line is
"user must approve before launch": `plan()` has no side effects, `accept()`
makes a draft with no mailbox and nobody enrolled, and 3.5's panel still
stands between that and a message.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from apps.ai.providers.base import AIProviderError
from apps.ai.providers.stub import ExplodingProvider, StubProvider
from apps.ai.schemas import (
    CampaignPlan,
    PlannedObjection,
    PlannedStep,
    PlanTargeting,
    SignalType,
)
from apps.campaigns import planner, services
from apps.campaigns.models import Campaign, Enrollment, Offer
from apps.common.tenancy import tenant_context
from apps.companies import services as company_services
from apps.contacts import services as contact_services
from apps.organizations.roles import Role

pytestmark = pytest.mark.django_db

PLAN_URL = "/api/v1/campaigns/plan"
ACCEPT_URL = "/api/v1/campaigns/plan/accept"

BRIEF = "I sell AI chat support to Nigerian fintech companies."


def a_plan(**overrides: Any) -> CampaignPlan:
    """A plan that passes verification unless a test breaks one thing."""
    defaults: dict[str, Any] = {
        "name": "Nigerian fintech chat support",
        "strategy": (
            "Aimed at fintechs whose support volume is growing faster than "
            "their team. Lead on the hiring signal and keep it to three lines."
        ),
        "offer_name": "Free two-week pilot",
        "offer_description": "We run the chat agent on one queue for two weeks.",
        "targeting": PlanTargeting(
            countries=["NG"],
            industries=["fintech", "payments"],
            employee_ranges=["11-50", "51-200"],
            job_titles=["Head of Customer Support", "COO"],
            signals=[SignalType.HIRING],
            exclusions=["banks, which buy through procurement"],
        ),
        "sequence": [
            PlannedStep(
                position=1,
                purpose="open on the support hiring signal",
                delay_days=0,
                subject="support hiring",
                body="Noticed the support hiring. We handle the repeat questions.",
            ),
            PlannedStep(
                position=2,
                purpose="short nudge",
                delay_days=4,
                subject="worth a look?",
                body="Still happy to run this on one queue for two weeks.",
            ),
        ],
        "objections": [
            PlannedObjection(
                objection="Our questions are too specific for a bot.",
                response="Then it should only take the repeat ones. That is the pilot.",
            )
        ],
        "qualification_questions": ["How many support messages a day?"],
        "assumptions": [
            "Assumed company size 11-200, since the brief did not say.",
            "Assumed the support lead buys rather than engineering.",
        ],
    }
    return CampaignPlan(**(defaults | overrides))


@pytest.fixture
def make_person(organization: Any) -> Callable[..., Any]:
    def _make(email: str, *, country: str = "NG", industry: str = "fintech") -> Any:
        with tenant_context(organization=organization):
            company, _ = company_services.upsert_company(
                organization=organization,
                source="test",
                domain=email.split("@", 1)[1],
                name="Prospect Ltd",
                country=country,
                industry=industry,
                employee_range="11-50",
            )
            person, _ = contact_services.upsert_person(
                organization=organization,
                company=company,
                email=email,
                source="test",
                full_name="A Buyer",
                country=country,
            )
            return person

    return _make


# --------------------------------------------------------------------------- #
# What the planner is not allowed to invent
# --------------------------------------------------------------------------- #


def test_a_plan_naming_a_company_is_rejected() -> None:
    """The central test. A plausible company name reads as research."""
    verdict = planner.verify(
        a_plan(strategy="Start with paystack.com, they have the biggest support load.")
    )

    assert not verdict.accepted
    assert "names a specific company" in verdict.reason
    assert "your own records" in verdict.reason


def test_a_plan_naming_an_address_is_rejected() -> None:
    verdict = planner.verify(
        a_plan(
            sequence=[
                PlannedStep(
                    position=1,
                    purpose="open",
                    subject="support",
                    body="Reply here or write to dayo@flutterwave.com directly.",
                )
            ]
        )
    )

    assert not verdict.accepted
    assert "dayo@flutterwave.com" in verdict.reason


def test_ordinary_strategy_prose_is_not_mistaken_for_a_company() -> None:
    """The detector has to leave real plans alone, or it is a nuisance that
    gets switched off."""
    verdict = planner.verify(
        a_plan(
            strategy=(
                "Aimed at Series A fintechs in Lagos and Abuja. Lead with the "
                "support hiring signal, mention the two-week pilot, and do not "
                "mention pricing."
            )
        )
    )

    assert verdict.accepted, verdict.problems


def test_an_invented_company_size_is_rejected() -> None:
    """A size the database never stores would match nothing, silently."""
    verdict = planner.verify(
        a_plan(targeting=PlanTargeting(countries=["NG"], employee_ranges=["50-100"]))
    )

    assert not verdict.accepted
    assert "50-100" in verdict.reason
    assert "match nothing" in verdict.reason


def test_an_invalid_size_is_dropped_from_the_query_not_passed_through() -> None:
    """Belt to the braces: if one ever slips past verification, it must not
    silently produce an audience of zero."""
    filters = planner.filters_for(
        a_plan(targeting=PlanTargeting(countries=["NG"], employee_ranges=["11-50", "50-100"]))
    )

    assert filters.employee_ranges == ["11-50"]


def test_a_sequence_with_gaps_is_rejected() -> None:
    verdict = planner.verify(
        a_plan(
            sequence=[
                PlannedStep(position=1, purpose="open", subject="a", body="a"),
                PlannedStep(position=3, purpose="nudge", subject="b", body="b"),
            ]
        )
    )

    assert not verdict.accepted
    assert "numbered from one" in verdict.reason


def test_a_first_message_that_waits_is_rejected() -> None:
    verdict = planner.verify(
        a_plan(
            sequence=[PlannedStep(position=1, purpose="open", delay_days=3, subject="a", body="a")]
        )
    )

    assert not verdict.accepted
    assert "first message waits" in verdict.reason


def test_the_filters_only_count_contactable_companies(organization: Any) -> None:
    """An estimate that counts companies with no contact overstates what the
    campaign can do, and the number exists to be trusted before a launch."""
    filters = planner.filters_for(a_plan())

    assert filters.contactable_only is True


# --------------------------------------------------------------------------- #
# The audience is a count, not a list
# --------------------------------------------------------------------------- #


def test_the_audience_is_counted_from_the_workspace(organization: Any, make_person: Any) -> None:
    for index in range(3):
        make_person(f"p{index}@fin{index}.example")

    with tenant_context(organization=organization):
        estimate = planner.audience_estimate(
            organization=organization,
            plan=a_plan(targeting=PlanTargeting(countries=["NG"], industries=["fintech"])),
        )

    assert estimate["matching"] == 3
    assert estimate["note"] == ""


def test_an_empty_workspace_says_so_rather_than_inventing_prospects(
    organization: Any,
) -> None:
    """The most useful finding the planner can produce: the idea is fine and
    the database is empty, so the fix is discovery rather than a new plan."""
    with tenant_context(organization=organization):
        estimate = planner.audience_estimate(organization=organization, plan=a_plan())

    assert estimate["matching"] == 0
    assert "Nothing in your workspace matches" in estimate["note"]
    assert "run discovery or import a list" in estimate["note"]


def test_a_signal_filter_that_matches_nobody_is_explained(
    organization: Any, make_person: Any
) -> None:
    """ "Nobody matches" and "nobody matches right now" have different fixes,
    so the estimate distinguishes them."""
    make_person("one@fintech.example")

    with tenant_context(organization=organization):
        estimate = planner.audience_estimate(
            organization=organization,
            plan=a_plan(
                targeting=PlanTargeting(
                    countries=["NG"],
                    industries=["fintech"],
                    signals=[SignalType.FUNDING],
                )
            ),
        )

    assert estimate["matching"] == 0
    assert estimate["matching_without_signals"] == 1
    assert "none has one of the buying signals" in estimate["note"]
    assert "wait for one to appear" in estimate["note"]


def test_the_audience_is_scoped_to_one_organization(
    organization: Any, other_organization: Any, make_person: Any
) -> None:
    make_person("one@fintech.example")

    with tenant_context(organization=other_organization):
        estimate = planner.audience_estimate(
            organization=other_organization,
            plan=a_plan(targeting=PlanTargeting(countries=["NG"], industries=["fintech"])),
        )

    assert estimate["matching"] == 0


# --------------------------------------------------------------------------- #
# Planning creates nothing
# --------------------------------------------------------------------------- #


def test_planning_has_no_side_effects(organization: Any, make_person: Any) -> None:
    """Section 37 requires approval before launch, and a plan that created a
    campaign would have skipped the approval it was asked to wait for."""
    make_person("one@fintech.example")

    with tenant_context(organization=organization):
        result = planner.plan(
            organization=organization,
            brief=BRIEF,
            provider=StubProvider(responses=[a_plan()]),
        )

        assert result.accepted
        assert Campaign.objects.count() == 0
        assert Offer.objects.count() == 0


def test_an_empty_brief_asks_for_one_rather_than_guessing(organization: Any) -> None:
    with tenant_context(organization=organization):
        result = planner.plan(organization=organization, brief="   ")

    assert result.plan is None
    assert "Describe the campaign you want." in result.problems


def test_a_model_failure_is_reported_not_raised(organization: Any) -> None:
    """A screen is waiting on this, and "the planner is unavailable" is a
    better answer than a stack trace."""
    with tenant_context(organization=organization):
        result = planner.plan(
            organization=organization,
            brief=BRIEF,
            provider=ExplodingProvider(AIProviderError("model is down")),
        )

    assert result.plan is None
    assert not result.accepted
    assert "could not run" in result.problems[0]


def test_a_rejected_plan_is_returned_with_its_reasons(organization: Any) -> None:
    """Shown rather than hidden: the customer should see what the planner
    produced and why it was refused."""
    bad = a_plan(strategy="Open with paystack.com, they are the obvious one.")

    with tenant_context(organization=organization):
        result = planner.plan(
            organization=organization, brief=BRIEF, provider=StubProvider(responses=[bad])
        )

    assert result.plan is not None
    assert not result.accepted
    assert "names a specific company" in " ".join(result.problems)
    assert result.audience == {}


# --------------------------------------------------------------------------- #
# Accepting creates a draft, and only a draft
# --------------------------------------------------------------------------- #


def test_accepting_creates_a_draft_that_cannot_send(organization: Any, owner: Any) -> None:
    with tenant_context(organization=organization):
        campaign = planner.accept(organization=organization, plan=a_plan(), user=owner)

    assert campaign.status == "draft"
    assert campaign.steps.count() == 2
    assert campaign.mailboxes.count() == 0, "no mailbox, so nothing can be sent"
    assert Enrollment.all_objects.filter(campaign=campaign).count() == 0
    assert not campaign.can_launch
    assert campaign.created_by_id == owner.pk


def test_the_sequence_keeps_its_order_and_delays(organization: Any) -> None:
    with tenant_context(organization=organization):
        campaign = planner.accept(organization=organization, plan=a_plan())
        steps = list(campaign.steps.order_by("position"))

    assert [step.position for step in steps] == [1, 2]
    assert steps[0].delay_days == 0
    assert steps[1].delay_days == 4
    assert steps[0].subject == "support hiring"
    assert steps[0].name == "open on the support hiring signal"


def test_the_offer_becomes_a_reusable_offer(organization: Any) -> None:
    """So the arm reporting in 3.3h can compare it against another offer."""
    with tenant_context(organization=organization):
        planner.accept(organization=organization, plan=a_plan())

        offer = Offer.objects.get(name="Free two-week pilot")
        assert "one queue for two weeks" in offer.description


def test_accepting_the_same_plan_twice_reuses_the_offer(organization: Any) -> None:
    with tenant_context(organization=organization):
        planner.accept(organization=organization, plan=a_plan())
        planner.accept(organization=organization, plan=a_plan(name="Second run"))

        assert Offer.objects.filter(name="Free two-week pilot").count() == 1


def test_a_plan_with_no_offer_creates_none(organization: Any) -> None:
    with tenant_context(organization=organization):
        planner.accept(organization=organization, plan=a_plan(offer_name="", offer_description=""))

        assert Offer.objects.count() == 0


def test_accepting_re_verifies_the_plan(organization: Any) -> None:
    """It has been through a human and a form by this point, so it is checked
    again rather than trusted."""
    with tenant_context(organization=organization):
        with pytest.raises(services.CampaignError) as exc:
            planner.accept(
                organization=organization,
                plan=a_plan(strategy="Try paystack.com first."),
            )

    assert "names a specific company" in str(exc.value)


def test_the_targeting_is_kept_on_the_campaign_for_reporting(
    organization: Any,
) -> None:
    with tenant_context(organization=organization):
        campaign = planner.accept(organization=organization, plan=a_plan())

    assert campaign.countries == ["NG"]
    assert campaign.industries == ["fintech", "payments"]


# --------------------------------------------------------------------------- #
# The API
# --------------------------------------------------------------------------- #


def test_the_plan_endpoint_returns_a_plan_and_an_audience(
    organization: Any, owner: Any, make_person: Any, auth_client: Any, monkeypatch: Any
) -> None:
    make_person("one@fintech.example")
    # No signal filter, so the count is a plain match on the targeting. The
    # signal case has its own test, because a zero caused by waiting for a
    # trigger means something different from an empty database.
    plan_without_signals = a_plan(targeting=PlanTargeting(countries=["NG"], industries=["fintech"]))
    monkeypatch.setattr(
        "apps.ai.runner.get_provider",
        lambda: StubProvider(responses=[plan_without_signals]),
    )

    client = auth_client(owner, organization)
    response = client.post(PLAN_URL, {"brief": BRIEF}, format="json")

    assert response.status_code == 200
    body = response.json()
    assert body["usable"] is True
    assert body["plan"]["name"] == "Nigerian fintech chat support"
    assert body["audience"]["matching"] == 1
    # The filters are returned so a client can show what was searched.
    assert body["audience"]["filters"]["countries"] == ["NG"]


def test_the_plan_endpoint_does_not_create_a_campaign(
    organization: Any, owner: Any, auth_client: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr("apps.ai.runner.get_provider", lambda: StubProvider(responses=[a_plan()]))

    client = auth_client(owner, organization)
    client.post(PLAN_URL, {"brief": BRIEF}, format="json")

    with tenant_context(organization=organization):
        assert Campaign.objects.count() == 0


def test_accepting_through_the_api_creates_a_draft(
    organization: Any, owner: Any, auth_client: Any
) -> None:
    client = auth_client(owner, organization)

    response = client.post(
        ACCEPT_URL,
        {"plan": a_plan().model_dump(mode="json"), "name": "Renamed by a human"},
        format="json",
    )

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Renamed by a human"
    assert body["status"] == "draft"
    assert len(body["steps"]) == 2


def test_the_api_refuses_a_plan_that_names_a_company(
    organization: Any, owner: Any, auth_client: Any
) -> None:
    client = auth_client(owner, organization)
    bad = a_plan(strategy="Open with paystack.com.").model_dump(mode="json")

    response = client.post(ACCEPT_URL, {"plan": bad}, format="json")

    assert response.status_code == 400
    assert "names a specific company" in str(response.json())


def test_the_api_rejects_a_malformed_plan(organization: Any, owner: Any, auth_client: Any) -> None:
    """A human edited this in a form, so it is re-validated against the same
    schema the model answered against."""
    client = auth_client(owner, organization)

    response = client.post(ACCEPT_URL, {"plan": {"name": "Only a name"}}, format="json")

    assert response.status_code == 400
    assert "plan" in response.json().get("errors", response.json())


def test_a_sales_rep_cannot_plan_a_campaign(
    organization: Any, make_member: Any, auth_client: Any
) -> None:
    """Planning spends money on an advanced-tier call and produces something
    that will be sent under the company's name."""
    member = make_member(organization=organization, role=Role.SALES_REP)
    client = auth_client(member.user, organization)

    response = client.post(PLAN_URL, {"brief": BRIEF}, format="json")

    assert response.status_code == 403


def test_the_plan_route_is_not_matched_as_a_campaign_id(
    organization: Any, owner: Any, auth_client: Any, monkeypatch: Any
) -> None:
    """``/campaigns/plan`` is declared before the router, or "plan" is read as
    a campaign's public_id and the endpoint 404s."""
    monkeypatch.setattr("apps.ai.runner.get_provider", lambda: StubProvider(responses=[a_plan()]))
    client = auth_client(owner, organization)

    response = client.post(PLAN_URL, {"brief": BRIEF}, format="json")

    assert response.status_code != 404
