"""Finding companies the workspace does not have (PRD sections 29, 61, 84).

The rules under test: with no provider the product says so and invents
nothing; a provider with no licence is refused; whatever a provider returns
is untrusted and goes through the same pipeline as an uploaded file; and the
platform, not the provider, decides how many companies a run may add.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from django.test import override_settings

from apps.common.tenancy import tenant_context
from apps.companies.models import Company
from apps.intelligence.icp_models import ICP
from apps.leads.discovery import registry, service
from apps.leads.discovery.base import Candidate, Criteria, ProviderError
from apps.leads.models import DiscoveryRun, Lead, SourceKind
from apps.organizations.roles import Role

pytestmark = pytest.mark.django_db

URL = "/api/v1/leads/discovery"


class FakeProvider:
    key = "fake"
    label = "Fake licensed data"
    usage_license = "Test licence"
    is_sample = False
    seen: Criteria | None = None
    results: list[Candidate] = []

    def search(self, criteria: Criteria) -> list[Candidate]:
        FakeProvider.seen = criteria
        return list(FakeProvider.results)


class NoLicence(FakeProvider):
    usage_license = "  "


class Broken(FakeProvider):
    def search(self, criteria: Criteria) -> list[Candidate]:
        raise ProviderError("Quota exceeded at the provider.")


@pytest.fixture
def icp(organization: Any) -> ICP:
    with tenant_context(organization=organization):
        return ICP.objects.create(
            organization=organization,
            name="Fleets",
            industries=["Logistics"],
            countries=["ng"],
            is_active=True,
        )


@pytest.fixture
def client(auth_client: Callable[..., Any], owner: Any, organization: Any) -> Any:
    return auth_client(owner, organization)


def use(monkeypatch: pytest.MonkeyPatch, cls: type | None) -> None:
    monkeypatch.setattr(registry, "get_provider", lambda: cls() if cls else None)
    monkeypatch.setattr(service, "get_provider", lambda: cls() if cls else None)


def test_no_provider_is_reported_and_nothing_is_invented(
    client: Any, icp: ICP, monkeypatch
) -> None:
    use(monkeypatch, None)

    assert client.get(f"{URL}/status").json()["available"] is False
    response = client.post(f"{URL}/run", {}, format="json")

    assert response.status_code == 400
    with tenant_context(organization=icp.organization):
        assert Company.objects.count() == 0


def test_sample_data_is_refused_unless_allowed(client: Any, icp: ICP) -> None:
    with override_settings(PROSPECT_PROVIDER="sample", PROSPECT_ALLOW_SAMPLE=False):
        assert client.post(f"{URL}/run", {}, format="json").status_code == 400


def test_sample_run_is_labelled_and_uses_reserved_domains(
    client: Any, icp: ICP, organization: Any
) -> None:
    with override_settings(PROSPECT_PROVIDER="sample", PROSPECT_ALLOW_SAMPLE=True):
        response = client.post(f"{URL}/run", {"limit": 5}, format="json")

    assert response.status_code == 201, response.content
    body = response.json()
    assert body["is_sample"] is True
    assert body["added"] == 5
    with tenant_context(organization=organization):
        assert all(c.domain.endswith(".example") for c in Company.objects.all())
        assert Lead.objects.filter(icp=icp).count() == 5


def test_results_become_leads_with_a_provider_source(
    client: Any, icp: ICP, organization: Any, monkeypatch
) -> None:
    FakeProvider.results = [
        Candidate(
            company="Acme Haulage", website="https://acme-haulage.example", country="Nigeria"
        ),
        Candidate(company="Beta Freight", website="beta.example", country="KE"),
    ]
    use(monkeypatch, FakeProvider)

    body = client.post(f"{URL}/run", {}, format="json").json()

    assert (body["returned"], body["added"], body["rejected"]) == (2, 2, 0)
    assert FakeProvider.seen.countries == ("NG",)  # type: ignore[union-attr]
    with tenant_context(organization=organization):
        lead = Lead.objects.get(company__name="Acme Haulage")
        assert lead.source.kind == SourceKind.PROVIDER
        assert lead.source.usage_license == "Test licence"


def test_a_second_run_enriches_instead_of_duplicating(
    client: Any, icp: ICP, organization: Any, monkeypatch
) -> None:
    FakeProvider.results = [Candidate(company="Acme", website="acme.example")]
    use(monkeypatch, FakeProvider)

    client.post(f"{URL}/run", {}, format="json")
    second = client.post(f"{URL}/run", {}, format="json").json()

    assert (second["added"], second["already_known"]) == (0, 1)
    with tenant_context(organization=organization):
        assert Company.objects.count() == 1
        assert Lead.objects.count() == 1


def test_a_candidate_with_nothing_usable_is_rejected_not_fatal(
    client: Any, icp: ICP, monkeypatch
) -> None:
    FakeProvider.results = [
        Candidate(company=""),
        Candidate(company="Good", website="good.example"),
    ]
    use(monkeypatch, FakeProvider)

    body = client.post(f"{URL}/run", {}, format="json").json()

    assert (body["added"], body["rejected"]) == (1, 1)


def test_a_provider_cannot_exceed_the_cap(
    client: Any, icp: ICP, organization: Any, monkeypatch
) -> None:
    FakeProvider.results = [Candidate(company=f"C{i}", website=f"c{i}.example") for i in range(50)]
    use(monkeypatch, FakeProvider)

    with override_settings(DISCOVERY_MAX_PER_RUN=10):
        body = client.post(f"{URL}/run", {"limit": 40}, format="json").json()

    assert body["returned"] == 10
    with tenant_context(organization=organization):
        assert Company.objects.count() == 10


def test_the_daily_limit_stops_a_run(client: Any, icp: ICP, monkeypatch) -> None:
    FakeProvider.results = [Candidate(company=f"C{i}", website=f"c{i}.example") for i in range(5)]
    use(monkeypatch, FakeProvider)

    with override_settings(DISCOVERY_DAILY_LIMIT=5):
        assert client.post(f"{URL}/run", {}, format="json").status_code == 201
        assert client.post(f"{URL}/run", {}, format="json").status_code == 400


def test_a_provider_without_a_licence_is_refused(client: Any, icp: ICP, monkeypatch) -> None:
    use(monkeypatch, NoLicence)

    assert client.post(f"{URL}/run", {}, format="json").status_code == 400


def test_a_provider_failure_is_recorded_not_raised(
    client: Any, icp: ICP, organization: Any, monkeypatch
) -> None:
    use(monkeypatch, Broken)

    body = client.post(f"{URL}/run", {}, format="json").json()

    assert body["status"] == "failed"
    assert "Quota" in body["error_message"]
    with tenant_context(organization=organization):
        assert DiscoveryRun.objects.count() == 1


def test_an_icp_that_names_nothing_is_refused(
    client: Any, icp: ICP, organization: Any, monkeypatch
) -> None:
    use(monkeypatch, FakeProvider)
    with tenant_context(organization=organization):
        ICP.objects.filter(pk=icp.pk).update(industries=[], countries=[])

    assert client.post(f"{URL}/run", {}, format="json").status_code == 400


def test_a_viewer_cannot_run_a_search(
    auth_client: Callable[..., Any],
    make_member: Callable[..., Any],
    organization: Any,
    icp: ICP,
    monkeypatch,
) -> None:
    use(monkeypatch, FakeProvider)
    viewer = make_member(organization, Role.VIEWER).user

    assert (
        auth_client(viewer, organization).post(f"{URL}/run", {}, format="json").status_code == 403
    )


def test_runs_are_not_visible_to_another_organization(
    client: Any,
    icp: ICP,
    other_organization: Any,
    auth_client: Callable[..., Any],
    make_member: Callable[..., Any],
    monkeypatch,
) -> None:
    FakeProvider.results = [Candidate(company="Acme", website="acme.example")]
    use(monkeypatch, FakeProvider)
    client.post(f"{URL}/run", {}, format="json")

    other = auth_client(make_member(other_organization, Role.ADMIN).user, other_organization)

    assert other.get(URL).json()["results"] == []
