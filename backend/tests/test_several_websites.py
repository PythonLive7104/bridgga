"""Several websites in one workspace (PRD section 26).

A website is a company profile, and its ICPs and market ranking hang off it.
Exactly one is active and the rest of the product reads that one. What these
tests guard is the way it goes wrong: a second website quietly seeing the
first one's buyers, or switching leaving two sites active.
"""

from __future__ import annotations

from typing import Any

import pytest

from apps.common.tenancy import tenant_context
from apps.intelligence import agents, websites
from apps.intelligence.models import ICP, CompanyProfile, active_profile

pytestmark = pytest.mark.django_db

URL = "/api/v1/intelligence/websites"


@pytest.fixture
def first_site(organization: Any) -> CompanyProfile:
    profile = agents.get_or_create_profile(organization=organization)
    with tenant_context(organization=organization):
        profile.website = "https://one.example"
        profile.save()
    return profile


def test_adding_a_website_switches_to_it(organization: Any, first_site: Any) -> None:
    second = websites.add_website(organization=organization, url="two.example")

    assert second.website == "https://two.example"
    assert active_profile(organization).pk == second.pk
    with tenant_context(organization=organization):
        assert CompanyProfile.objects.filter(is_active=True).count() == 1


def test_the_same_website_cannot_be_added_twice(organization: Any, first_site: Any) -> None:
    with pytest.raises(websites.WebsiteError, match="already"):
        websites.add_website(organization=organization, url="https://www.one.example/pricing")


def test_nonsense_is_refused(organization: Any, first_site: Any) -> None:
    with pytest.raises(websites.WebsiteError):
        websites.add_website(organization=organization, url="not a website")


def test_a_workspace_has_a_ceiling(organization: Any, first_site: Any, settings: Any) -> None:
    settings.MAX_WEBSITES_PER_WORKSPACE = 1

    with pytest.raises(websites.WebsiteError, match="can hold 1"):
        websites.add_website(organization=organization, url="two.example")


def test_each_website_has_its_own_icps(
    organization: Any, owner: Any, first_site: Any, auth_client: Any
) -> None:
    """The whole point. Website two must not inherit website one's buyers."""
    with tenant_context(organization=organization):
        ICP.objects.create(
            organization=organization, profile=first_site, name="Fleets", is_active=True
        )
    client = auth_client(owner, organization)
    assert [row["name"] for row in client.get("/api/v1/intelligence/icps").data["results"]] == [
        "Fleets"
    ]

    websites.add_website(organization=organization, url="two.example")

    assert client.get("/api/v1/intelligence/icps").data["results"] == []


def test_switching_back_restores_the_first_websites_work(
    organization: Any, owner: Any, first_site: Any, auth_client: Any
) -> None:
    with tenant_context(organization=organization):
        ICP.objects.create(organization=organization, profile=first_site, name="Fleets")
    websites.add_website(organization=organization, url="two.example")
    client = auth_client(owner, organization)

    client.post(f"{URL}/{first_site.public_id}")

    assert len(client.get("/api/v1/intelligence/icps").data["results"]) == 1


def test_both_websites_can_each_have_an_active_icp(organization: Any, first_site: Any) -> None:
    second = websites.add_website(organization=organization, url="two.example")
    with tenant_context(organization=organization):
        ICP.objects.create(organization=organization, profile=first_site, name="A", is_active=True)
        ICP.objects.create(organization=organization, profile=second, name="B", is_active=True)


def test_the_list_marks_the_active_one(
    organization: Any, owner: Any, first_site: Any, auth_client: Any
) -> None:
    websites.add_website(organization=organization, url="two.example")

    rows = auth_client(owner, organization).get(URL).data["results"]

    assert [r["is_active"] for r in rows] == [False, True]


def test_the_only_website_cannot_be_removed(organization: Any, first_site: Any) -> None:
    with pytest.raises(websites.WebsiteError, match="only website"):
        websites.remove(profile=first_site)


def test_removing_the_active_one_activates_another(organization: Any, first_site: Any) -> None:
    second = websites.add_website(organization=organization, url="two.example")

    websites.remove(profile=second)

    assert active_profile(organization).pk == first_site.pk
    assert active_profile(organization).is_active


def test_another_workspace_cannot_switch_to_my_website(
    organization: Any, other_organization: Any, first_site: Any, auth_client: Any
) -> None:
    client = auth_client(other_organization.created_by, other_organization)

    assert client.post(f"{URL}/{first_site.public_id}").status_code == 404
    assert client.delete(f"{URL}/{first_site.public_id}").status_code == 404


def test_a_viewer_cannot_add_a_website(
    organization: Any, first_site: Any, make_member: Any, auth_client: Any
) -> None:
    from apps.organizations.roles import Role

    member = make_member(organization=organization, role=Role.VIEWER)

    response = auth_client(member.user, organization).post(URL, {"website": "two.example"})

    assert response.status_code == 403


def test_an_icp_made_by_hand_belongs_to_the_active_website(
    organization: Any, owner: Any, first_site: Any, auth_client: Any
) -> None:
    second = websites.add_website(organization=organization, url="two.example")
    client = auth_client(owner, organization)

    response = client.post("/api/v1/intelligence/icps", {"name": "Agencies"}, format="json")

    assert response.status_code == 201, response.content
    with tenant_context(organization=organization):
        assert ICP.objects.get(name="Agencies").profile_id == second.pk
