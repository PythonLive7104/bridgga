"""The pricing page's data (PRD section 68)."""

from __future__ import annotations

import pytest
from rest_framework.test import APIClient

from apps.billing.models import Plan, PlanTier

pytestmark = pytest.mark.django_db

URL = "/api/v1/public/plans"


@pytest.fixture
def plans() -> None:
    Plan.objects.create(
        tier=PlanTier.FREE, name="Free", sort_order=0, ai_monthly_cap_minor=500, included_credits=50
    )
    Plan.objects.create(
        tier=PlanTier.STARTER, name="Starter", monthly_price_minor=4900, sort_order=1, max_seats=3
    )
    Plan.objects.create(tier=PlanTier.ENTERPRISE, name="Enterprise", is_public=False, sort_order=4)


def test_anyone_can_read_the_public_plans(plans: None) -> None:
    response = APIClient().get(URL)

    assert response.status_code == 200
    assert [p["name"] for p in response.json()["plans"]] == ["Free", "Starter"]


def test_a_private_plan_is_not_listed(plans: None) -> None:
    names = [p["name"] for p in APIClient().get(URL).json()["plans"]]

    assert "Enterprise" not in names


def test_internal_controls_are_not_exposed(plans: None) -> None:
    free = APIClient().get(URL).json()["plans"][0]

    assert "ai_monthly_cap_minor" not in free
    assert "included_credits" not in free
    assert free["monthly_price_minor"] == 0
