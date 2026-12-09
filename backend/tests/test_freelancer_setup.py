"""Selling as a freelancer (PRD section 26).

A freelancer tells the product what they sell, what they charge and what they
have done. The risk is that the product says more than they told it: a result
nobody delivered, in a first-person cold email, is the end of a freelancer's
name. So most of these tests are about proof staying exactly as written and
never being produced by an analysis.
"""

from __future__ import annotations

from typing import Any

import pytest

from apps.common.tenancy import tenant_context
from apps.intelligence import agents, icp_agents, seller
from apps.intelligence.models import ProfileStatus
from apps.intelligence.research_agents import build_seller_context

pytestmark = pytest.mark.django_db

URL = "/api/v1/intelligence/company-profile"

SETUP = {
    "seller_kind": "freelancer",
    "freelancer_services": ["Django development", "API integrations"],
    "freelancer_rate_note": "From $40 an hour, or fixed-price projects",
    "freelancer_availability": "Taking new clients from January",
    "freelancer_proof": [{"result": "Cut an invoice parser's runtime from 40s to 6s", "link": ""}],
}


@pytest.fixture
def profile(organization: Any) -> Any:
    record = agents.get_or_create_profile(organization=organization)
    with tenant_context(organization=organization):
        record.company_name = "Solo Dev"
        record.one_line_summary = "Builds Django back ends."
        record.status = ProfileStatus.CONFIRMED
        record.save()
    return record


def test_a_business_is_the_default(profile: Any) -> None:
    assert profile.seller_kind == "business"
    assert seller.freelancer_lines(profile) == []


def test_a_freelancer_can_save_their_details(
    organization: Any, owner: Any, profile: Any, auth_client: Any
) -> None:
    response = auth_client(owner, organization).patch(URL, SETUP, format="json")

    assert response.status_code == 200, response.content
    body = response.json()
    assert body["seller_kind"] == "freelancer"
    assert body["freelancer_services"] == ["Django development", "API integrations"]
    assert body["freelancer_proof"][0]["result"].startswith("Cut an invoice")


def test_the_details_reach_the_icp_agent(profile: Any) -> None:
    profile.seller_kind = "freelancer"
    profile.freelancer_services = ["Django development"]
    profile.freelancer_rate_note = "From $40 an hour"

    text = icp_agents.describe_profile(profile)

    assert "ONE FREELANCER" in text
    assert "Django development" in text
    assert "From $40 an hour" in text


def test_the_details_reach_research_and_messages(organization: Any, profile: Any) -> None:
    with tenant_context(organization=organization):
        for key, value in SETUP.items():
            setattr(profile, key, value)
        profile.save()

    context = build_seller_context(organization=organization)

    assert "ONE FREELANCER" in context
    assert "Cut an invoice parser's runtime from 40s to 6s" in context


def test_with_no_proof_the_agent_is_told_not_to_claim_any(profile: Any) -> None:
    profile.seller_kind = "freelancer"

    text = "\n".join(seller.freelancer_lines(profile))

    assert "supplied no past results" in text
    assert "Do not claim any" in text


def test_proof_is_cited_only_as_written(profile: Any) -> None:
    profile.seller_kind = "freelancer"
    profile.freelancer_proof = [{"result": "Grew signups 30%", "link": "https://x.example/case"}]

    text = "\n".join(seller.freelancer_lines(profile))

    assert "Grew signups 30% (https://x.example/case)" in text
    assert "never add, round up or rephrase" in text


def test_a_company_gets_none_of_this(profile: Any) -> None:
    profile.freelancer_proof = [{"result": "Grew signups 30%", "link": ""}]

    assert "freelancer" not in icp_agents.describe_profile(profile).lower()


def test_a_reanalysis_never_touches_the_freelancers_own_words(
    organization: Any, owner: Any, profile: Any, auth_client: Any
) -> None:
    """Analysis writes AI_FIELDS. The seller fields are not among them."""
    auth_client(owner, organization).patch(URL, SETUP, format="json")

    from apps.intelligence.models import CompanyProfile

    assert not set(CompanyProfile.SELLER_FIELDS) & set(CompanyProfile.AI_FIELDS)


@pytest.mark.parametrize(
    "bad",
    [
        {"freelancer_proof": [{"result": "x" * 301, "link": ""}]},
        {"freelancer_proof": [{"result": "ok", "link": "not a link"}]},
        {"freelancer_proof": [{"result": "ok", "link": ""}] * 9},
        {"freelancer_services": [f"s{n}" for n in range(11)]},
        {"seller_kind": "wizard"},
    ],
)
def test_bad_input_is_refused(
    organization: Any, owner: Any, profile: Any, auth_client: Any, bad: dict[str, Any]
) -> None:
    assert auth_client(owner, organization).patch(URL, bad, format="json").status_code == 400


def test_empty_proof_entries_are_dropped(
    organization: Any, owner: Any, profile: Any, auth_client: Any
) -> None:
    body = (
        auth_client(owner, organization)
        .patch(
            URL,
            {"freelancer_proof": [{"result": "  ", "link": ""}, {"result": "Real one"}]},
            format="json",
        )
        .json()
    )

    assert body["freelancer_proof"] == [{"result": "Real one", "link": ""}]


def test_a_viewer_cannot_change_it(
    organization: Any, profile: Any, make_member: Any, auth_client: Any
) -> None:
    from apps.organizations.roles import Role

    member = make_member(organization=organization, role=Role.VIEWER)

    assert (
        auth_client(member.user, organization).patch(URL, SETUP, format="json").status_code == 403
    )


def test_each_website_has_its_own_seller_details(organization: Any, profile: Any) -> None:
    from apps.intelligence import websites

    with tenant_context(organization=organization):
        profile.seller_kind = "freelancer"
        # A profile with a website, so adding another makes a new one rather
        # than filling in a blank.
        profile.website = "https://one.example"
        profile.save()
    second = websites.add_website(organization=organization, url="two.example")

    assert second.seller_kind == "business"
