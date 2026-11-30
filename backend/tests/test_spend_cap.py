"""The per-organization AI spend cap (Gate U).

Gate U asked for this before anybody outside could be given a login, and the
reasoning was arithmetic: a signup costs about twelve cents in onboarding
calls, plus a model call per prospect researched. Ten testers browsing freely
is real money, and nobody notices until the invoice.

Four things are defended here.

**The check happens before the call.** A cap checked afterwards is a receipt.
The test that matters asserts the provider was never reached.

**Unlimited is null, not a big number.** The same idiom `Plan` uses for its
other quotas, and a cap of zero is refused outright rather than silently read
as one or the other.

**A refusal is a sentence with numbers in it.** Whoever sees it is in the
middle of something: it names what is spent, what the cap is, when it resets
and who can raise it. Over HTTP it is a 402, not a 500.

**A new workspace is capped by default.** Unlimited-by-default is how a free
trial becomes a surprise bill.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.ai.providers.stub import StubProvider
from apps.ai.runner import run_prompt
from apps.billing import spend
from apps.billing.models import Plan, PlanTier, Subscription, UsageRecord
from apps.common.tenancy import tenant_context

pytestmark = pytest.mark.django_db


def charge(*, organization: Any, minor: int, at: Any = None) -> UsageRecord:
    """Record spend the way the runner does after a successful call."""
    with tenant_context(organization=organization):
        return UsageRecord.objects.create(
            organization=organization,
            metric="ai.tokens",
            quantity=1_000,
            estimated_cost_minor=minor,
            currency="USD",
            occurred_at=at or timezone.now(),
        )


def subscribe(*, organization: Any, cap_minor: int | None, override: int | None = None) -> Any:
    with tenant_context(organization=organization):
        plan, _ = Plan.objects.update_or_create(
            tier=PlanTier.STARTER,
            defaults={"name": "Starter", "ai_monthly_cap_minor": cap_minor},
        )
        subscription, _ = Subscription.objects.update_or_create(
            organization=organization,
            defaults={"plan": plan, "ai_cap_minor_override": override},
        )
        return subscription


# --------------------------------------------------------------------------- #
# What the cap is
# --------------------------------------------------------------------------- #


def test_a_workspace_with_no_subscription_is_capped_by_default(
    organization: Any,
) -> None:
    """Unlimited-by-default is how a free trial becomes a surprise bill."""
    assert spend.cap_minor_for(organization=organization) == spend.DEFAULT_CAP_MINOR


def test_the_plans_quota_wins_over_the_default(organization: Any) -> None:
    subscribe(organization=organization, cap_minor=9_900)

    assert spend.cap_minor_for(organization=organization) == 9_900


def test_an_override_wins_over_the_plan(organization: Any) -> None:
    """Support can raise one customer without editing the plan everybody
    else is on."""
    subscribe(organization=organization, cap_minor=9_900, override=50_000)

    assert spend.cap_minor_for(organization=organization) == 50_000


def test_a_plan_with_no_quota_means_unlimited_not_the_default(
    organization: Any,
) -> None:
    """Null is a deliberate "no cap". It is a different claim from an
    organization nobody has configured, and the two must not collapse."""
    subscribe(organization=organization, cap_minor=None)

    assert spend.cap_minor_for(organization=organization) is None
    assert spend.status(organization=organization).capped is False


def test_an_uncapped_workspace_is_always_allowed(organization: Any) -> None:
    subscribe(organization=organization, cap_minor=None)
    charge(organization=organization, minor=1_000_000)

    verdict = spend.check(organization=organization, estimate_minor=1_000_000)

    assert verdict.allowed
    assert verdict.remaining_minor is None, "an uncapped workspace reported a remainder"


# --------------------------------------------------------------------------- #
# The period
# --------------------------------------------------------------------------- #


def test_spend_outside_the_period_does_not_count(organization: Any) -> None:
    subscribe(organization=organization, cap_minor=1_000)
    charge(organization=organization, minor=900, at=timezone.now() - timedelta(days=60))

    verdict = spend.check(organization=organization, estimate_minor=50)

    assert verdict.spent_minor == 0
    assert verdict.allowed


def test_the_period_follows_the_subscription_when_one_is_set(
    organization: Any,
) -> None:
    """So the budget resets when the customer is charged, rather than on
    the first of the month."""
    subscription = subscribe(organization=organization, cap_minor=1_000)
    start = timezone.now() - timedelta(days=3)
    end = timezone.now() + timedelta(days=27)
    with tenant_context(organization=organization):
        subscription.current_period_start = start
        subscription.current_period_end = end
        subscription.save(update_fields=["current_period_start", "current_period_end"])

    period_start, period_end = spend.period_for(organization=organization)

    assert period_start == start
    assert period_end == end


def test_the_period_falls_back_to_the_calendar_month(organization: Any) -> None:
    """A customer asking "how much have we spent this month" means the
    month, not a rolling thirty days."""
    subscribe(organization=organization, cap_minor=1_000)

    start, end = spend.period_for(organization=organization)

    assert start.day == 1
    assert start.hour == 0
    assert end > start


# --------------------------------------------------------------------------- #
# The refusal
# --------------------------------------------------------------------------- #


def test_spending_up_to_the_cap_refuses_the_next_call(organization: Any) -> None:
    subscribe(organization=organization, cap_minor=1_000)
    charge(organization=organization, minor=1_000)

    verdict = spend.check(organization=organization, estimate_minor=1)

    assert not verdict.allowed
    assert "10.00" in verdict.message, "the refusal does not say what the cap is"
    assert verdict.remaining_minor == 0


def test_a_call_that_would_cross_the_cap_is_refused_before_it_runs(
    organization: Any,
) -> None:
    """Pre-flight. A cap checked afterwards is a receipt."""
    subscribe(organization=organization, cap_minor=1_000)
    charge(organization=organization, minor=900)

    verdict = spend.check(organization=organization, estimate_minor=200)

    assert not verdict.allowed
    assert "past its AI budget" in verdict.message


def test_a_refusal_names_the_numbers_the_period_and_who_can_change_it(
    organization: Any,
) -> None:
    """Whoever sees it is in the middle of something."""
    subscribe(organization=organization, cap_minor=500)
    charge(organization=organization, minor=500)

    message = spend.check(organization=organization, estimate_minor=10).message

    assert "5.00" in message
    assert "owner or admin" in message
    assert "Billing" in message
    assert "resets" in message


def test_the_status_reports_how_much_is_left(organization: Any) -> None:
    subscribe(organization=organization, cap_minor=1_000)
    charge(organization=organization, minor=250)

    status = spend.status(organization=organization)

    assert status.remaining_minor == 750
    assert status.used_percent == 25.0
    assert status.allowed


def test_the_overshoot_is_stated_rather_than_hidden(organization: Any) -> None:
    """Claiming an exact ceiling would be false, and the first person to see
    10.04 against a cap of 10.00 would stop believing the rest of the page."""
    subscribe(organization=organization, cap_minor=1_000)

    body = spend.status(organization=organization).as_dict()

    assert "within one call" in body["overshoot"]


# --------------------------------------------------------------------------- #
# Enforcement in the runner
# --------------------------------------------------------------------------- #


def test_the_provider_is_never_reached_once_the_cap_is_spent(
    organization: Any,
) -> None:
    """The assertion that matters: not that an error was raised, but that
    nothing was sent to a paid vendor."""
    subscribe(organization=organization, cap_minor=100)
    charge(organization=organization, minor=100)
    provider = StubProvider()

    with pytest.raises(spend.SpendCapReached):
        run_prompt(
            organization=organization,
            prompt="reply_classification",
            user_content="Tell me more.",
            provider=provider,
        )

    assert provider.calls == [], "a call was sent after the budget was spent"


def test_a_refused_call_writes_no_job_row(organization: Any) -> None:
    """Nothing was attempted and nothing was billed. A table of jobs full of
    calls that never happened would make the section 59 cost reporting wrong
    in the other direction."""
    from apps.ai.models import AIJob

    subscribe(organization=organization, cap_minor=100)
    charge(organization=organization, minor=100)

    with pytest.raises(spend.SpendCapReached):
        run_prompt(
            organization=organization,
            prompt="reply_classification",
            user_content="Tell me more.",
            provider=StubProvider(),
        )

    assert AIJob.all_objects.count() == 0


def test_a_call_within_budget_runs_normally(organization: Any) -> None:
    subscribe(organization=organization, cap_minor=100_000)
    provider = StubProvider()

    result = run_prompt(
        organization=organization,
        prompt="reply_classification",
        user_content="Tell me more.",
        provider=provider,
    )

    assert result.output is not None
    assert provider.calls, "the provider was not reached despite the budget"


def test_an_estimate_that_cannot_be_made_does_not_break_the_call(
    organization: Any,
) -> None:
    """A provider adapter without a working `count_tokens` is a bug in that
    adapter. Turning it into "your budget was refused" would send somebody
    to the billing page to fix a bug in our code."""
    subscribe(organization=organization, cap_minor=100_000)

    class NoCounter(StubProvider):
        name = "no-counter"

        def count_tokens(self, request: Any, *, spec: Any) -> int:
            raise RuntimeError("this adapter cannot count")

    result = run_prompt(
        organization=organization,
        prompt="reply_classification",
        user_content="Tell me more.",
        provider=NoCounter(),
    )

    assert result.output is not None


def test_a_workspace_over_its_cap_is_stopped_even_with_no_estimate(
    organization: Any,
) -> None:
    """The guarantee that matters does not need an estimate: being already
    over the cap is a fact, not a forecast."""
    subscribe(organization=organization, cap_minor=100)
    charge(organization=organization, minor=100)

    class NoCounter(StubProvider):
        name = "no-counter"

        def count_tokens(self, request: Any, *, spec: Any) -> int:
            raise RuntimeError("this adapter cannot count")

    provider = NoCounter()
    with pytest.raises(spend.SpendCapReached):
        run_prompt(
            organization=organization,
            prompt="reply_classification",
            user_content="Tell me more.",
            provider=provider,
        )

    assert provider.calls == []


def test_every_agent_is_covered_by_the_one_check(organization: Any) -> None:
    """The cap sits in the runner, so an agent added later is capped without
    its author remembering. This asserts the seam, not a list of agents."""
    import inspect

    from apps.ai import runner

    source = inspect.getsource(runner.run_prompt)
    assert "assert_within_cap" in source, (
        "the cap is no longer enforced in run_prompt -- every agent in the "
        "product has just become uncapped"
    )


# --------------------------------------------------------------------------- #
# The API
# --------------------------------------------------------------------------- #


def test_the_budget_endpoint_shows_the_cap_and_the_spend(
    auth_client: Any, owner: Any, organization: Any
) -> None:
    subscribe(organization=organization, cap_minor=1_000)
    charge(organization=organization, minor=400)
    client = auth_client(owner, organization)

    body = client.get("/api/v1/billing/ai-budget").json()

    assert body["capped"] is True
    assert body["cap_minor"] == 1_000
    assert body["spent_minor"] == 400
    assert body["remaining_minor"] == 600
    assert body["overshoot"]


def test_the_budget_can_be_raised(auth_client: Any, owner: Any, organization: Any) -> None:
    subscribe(organization=organization, cap_minor=1_000)
    client = auth_client(owner, organization)

    body = client.patch("/api/v1/billing/ai-budget", {"cap_minor": 50_000}, format="json").json()

    assert body["cap_minor"] == 50_000


def test_the_cap_can_be_removed_with_null_but_not_set_to_zero(
    auth_client: Any, owner: Any, organization: Any
) -> None:
    """A budget of zero would stop every AI feature. Null means unlimited,
    and the two must not be confusable."""
    subscribe(organization=organization, cap_minor=1_000)
    client = auth_client(owner, organization)

    zero = client.patch("/api/v1/billing/ai-budget", {"cap_minor": 0}, format="json")
    removed = client.patch("/api/v1/billing/ai-budget", {"cap_minor": None}, format="json")

    assert zero.status_code == 400
    assert "stop every AI feature" in str(zero.json())
    assert removed.status_code == 200
    assert removed.json()["capped"] is False


def test_hitting_the_cap_over_http_is_a_402_with_the_reason(
    auth_client: Any, owner: Any, organization: Any
) -> None:
    """Not a 500. The request was understood and refused for a reason the
    caller can act on."""
    from apps.messaging.conversation_models import Conversation

    subscribe(organization=organization, cap_minor=1)
    charge(organization=organization, minor=1)
    client = auth_client(owner, organization)

    # Any endpoint that runs an agent will do; the conversation brief is the
    # shortest path to one.
    with tenant_context(organization=organization):
        conversation = Conversation.objects.first()

    if conversation is None:
        # No thread in this fixture, so drive the runner directly and assert
        # the handler's mapping instead of the endpoint's.
        from apps.common.exceptions import api_exception_handler

        verdict = spend.check(organization=organization, estimate_minor=10)
        response = api_exception_handler(spend.SpendCapReached(verdict), {"request": None})
        assert response is not None
        assert response.status_code == 402
        assert "AI budget" in str(response.data)
        return

    response = client.post(f"/api/v1/conversations/{conversation.public_id}/brief")
    assert response.status_code == 402


def test_a_viewer_cannot_raise_the_budget(
    auth_client: Any, make_member: Any, organization: Any
) -> None:
    """Raising a spending limit is a billing decision."""
    from apps.organizations.roles import Role

    subscribe(organization=organization, cap_minor=1_000)
    member = make_member(organization=organization, role=Role.VIEWER)
    client = auth_client(member.user, organization)

    assert (
        client.patch("/api/v1/billing/ai-budget", {"cap_minor": 999_999}, format="json").status_code
        == 403
    )


@pytest.mark.tenancy
def test_one_workspaces_spend_does_not_consume_anothers_budget(
    organization: Any, other_organization: Any
) -> None:
    subscribe(organization=organization, cap_minor=1_000)
    subscribe(organization=other_organization, cap_minor=1_000)
    charge(organization=organization, minor=1_000)

    assert not spend.check(organization=organization, estimate_minor=1).allowed
    assert spend.check(organization=other_organization, estimate_minor=1).allowed
