"""The per-organization AI spend cap (Gate U).

Gate U asked for this before anybody outside could be given a login, and the
reasoning was arithmetic: each signup costs about twelve cents in onboarding
calls alone, plus a model call per prospect researched. Ten testers browsing
freely is real money, and nobody notices until the invoice.

## A cap checked after the call is not a cap

The check is **pre-flight**. It uses the provider's own token count through
the same estimator the pre-launch panel uses, so the number the cap reasons
about is the number that panel showed somebody.

## An estimate can be wrong, so this is a ceiling with a lip

A model may produce more output tokens than expected, and a cached read may
cost less. The guarantee is therefore not "you will never exceed the cap", it
is:

    spend stops within one call of the cap, and that call is the last one.

The maximum overshoot is one call's actual cost, and ``MAX_OVERSHOOT_NOTE``
says so wherever the cap is displayed. Claiming an exact ceiling would be
false, and the first person to see 10.04 against a cap of 10.00 would stop
believing every other number on the page.

## A period is a month somebody recognises

Aligned to the subscription's billing period where there is one, and the
calendar month otherwise. Not a rolling thirty days: a customer asked "how
much have we spent this month" means the month.

## Unlimited is null, not a large number

The idiom ``Plan`` already uses for its other quotas. A very large cap and no
cap are different claims, and a screen has to be able to say which.

## A new organization is capped by default

Unlimited-by-default is how a free trial becomes a surprise bill. The default
is generous next to what onboarding costs -- a tester will not meet it -- and
it exists so that an automated signup loop meets it instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog
from django.db.models import Sum
from django.utils import formats, timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.common.tenancy import tenant_context

logger = structlog.get_logger(__name__)

#: Minor units of USD per period for an organization with no plan quota of
#: its own. Five dollars: about forty onboardings, and far more than a person
#: evaluating the product will use. A script will meet it, which is the point.
DEFAULT_CAP_MINOR = 500

MAX_OVERSHOOT_NOTE = gettext_lazy(
    "Spend stops within one call of the cap. A model can return more than it "
    "was estimated to, so the last call may carry the total slightly past."
)


class SpendCapReached(Exception):
    """A model call was refused because the period's budget is spent.

    Carries a sentence for a person, not a status code: whoever sees it is in
    the middle of something and needs to know what happened, how much is
    spent, and who can raise it.
    """

    def __init__(self, verdict: Verdict) -> None:
        self.verdict = verdict
        super().__init__(verdict.message)


@dataclass
class Verdict:
    """Whether one more model call may be made, and the numbers behind it."""

    allowed: bool
    #: ``None`` means no cap, which is not the same as a very large one.
    cap_minor: int | None = None
    spent_minor: int = 0
    estimate_minor: int = 0
    period_start: datetime | None = None
    period_end: datetime | None = None
    message: str = ""

    @property
    def capped(self) -> bool:
        return self.cap_minor is not None

    @property
    def remaining_minor(self) -> int | None:
        if self.cap_minor is None:
            return None
        return max(self.cap_minor - self.spent_minor, 0)

    @property
    def used_percent(self) -> float | None:
        if not self.cap_minor:
            return None
        return round(self.spent_minor / self.cap_minor * 100, 1)

    def as_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "capped": self.capped,
            "cap_minor": self.cap_minor,
            "spent_minor": self.spent_minor,
            "remaining_minor": self.remaining_minor,
            "used_percent": self.used_percent,
            "period_start": self.period_start.isoformat() if self.period_start else None,
            "period_end": self.period_end.isoformat() if self.period_end else None,
            "message": self.message,
            "overshoot": str(MAX_OVERSHOOT_NOTE),
        }


def period_for(*, organization: Any, now: datetime | None = None) -> tuple[datetime, datetime]:
    """The window spend is measured over.

    The subscription's billing period where one is set, so the cap resets
    when the customer is charged rather than on the first of the month. The
    calendar month otherwise, because that is what somebody means.
    """
    from apps.billing.models import Subscription

    now = now or timezone.now()

    with tenant_context(organization=organization):
        subscription = Subscription.objects.first()

    if (
        subscription is not None
        and subscription.current_period_start is not None
        and subscription.current_period_end is not None
        and subscription.current_period_start <= now <= subscription.current_period_end
    ):
        return subscription.current_period_start, subscription.current_period_end

    start = now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )
    return start, end


def cap_minor_for(*, organization: Any) -> int | None:
    """This organization's cap, or ``None`` for no cap.

    Four states, in this order, and deliberately separate rather than
    squeezed into one nullable column:

    1. ``ai_cap_unlimited`` -- no cap for this workspace, whatever the plan
       says. Set explicitly by somebody with billing rights.
    2. ``ai_cap_minor_override`` -- this number, so support can raise one
       customer without editing a plan everybody else is on.
    3. the plan's own quota, where it sets one.
    4. ``DEFAULT_CAP_MINOR``, for a workspace nobody has configured.

    Overloading null to mean both "defer to the plan" and "no cap" is how a
    workspace ends up uncapped because somebody meant to reset it.
    """
    from apps.billing.models import Subscription

    with tenant_context(organization=organization):
        subscription = Subscription.objects.select_related("plan").first()

    if subscription is not None:
        if subscription.ai_cap_unlimited:
            return None
        if subscription.ai_cap_minor_override:
            return subscription.ai_cap_minor_override
        if subscription.plan is not None:
            # A plan that sets no quota is a deliberate "unlimited", not an
            # organization nobody has configured.
            return subscription.plan.ai_monthly_cap_minor or None

    return DEFAULT_CAP_MINOR


def website_limit(*, organization: Any) -> tuple[int | None, str]:
    """How many websites this workspace may hold, and the plan that says so.

    ``None`` is unlimited. A workspace with no subscription is on the Free
    plan's allowance, read from the catalogue so there is one number to change;
    if even that is missing (a database nobody has run ``seed_plans`` on) the
    setting stands in, so the answer is never "unlimited" by accident.
    """
    from django.conf import settings

    from apps.billing.models import Plan, PlanTier, Subscription

    with tenant_context(organization=organization):
        subscription = Subscription.objects.select_related("plan").first()

    plan = subscription.plan if subscription is not None else None
    if plan is None:
        plan = Plan.objects.filter(tier=PlanTier.FREE).first()
    if plan is None:
        return int(settings.DEFAULT_MAX_WEBSITES), "Free"
    return plan.max_websites, plan.name


def spent_minor(
    *, organization: Any, since: datetime | None = None, until: datetime | None = None
) -> int:
    """What this organization has spent on AI in the window, in minor units.

    Read from ``UsageRecord``, which the runner writes on every successful
    call. A failed call that still consumed tokens writes one too, so the cap
    counts what the vendor will bill rather than what the product got.
    """
    from apps.billing.models import UsageRecord

    with tenant_context(organization=organization):
        rows = UsageRecord.objects.filter(metric="ai.tokens")
        if since is not None:
            rows = rows.filter(occurred_at__gte=since)
        if until is not None:
            rows = rows.filter(occurred_at__lte=until)
        total = rows.aggregate(total=Sum("estimated_cost_minor"))["total"]
    return int(total or 0)


def status(*, organization: Any, now: datetime | None = None) -> Verdict:
    """Where this organization stands against its cap, with nothing pending."""
    return check(organization=organization, estimate_minor=0, now=now)


def check(*, organization: Any, estimate_minor: int = 0, now: datetime | None = None) -> Verdict:
    """Whether a call estimated at ``estimate_minor`` may proceed.

    Never raises. The caller decides whether a refusal is an exception or a
    message, because the answer differs: a user waiting on a screen gets a
    sentence, and a background sweep gets a log line and moves on.
    """
    start, end = period_for(organization=organization, now=now)
    cap = cap_minor_for(organization=organization)
    spent = spent_minor(organization=organization, since=start, until=end)

    verdict = Verdict(
        allowed=True,
        cap_minor=cap,
        spent_minor=spent,
        estimate_minor=max(int(estimate_minor), 0),
        period_start=start,
        period_end=end,
    )

    if cap is None:
        return verdict

    if spent >= cap:
        verdict.allowed = False
        verdict.message = _(
            "This workspace has used its AI budget for the period "
            "(%(spent).2f of %(cap).2f USD). "
            "An owner or admin can raise it in Billing, or it resets on %(date)s."
        ) % {
            "spent": spent / 100,
            "cap": cap / 100,
            "date": formats.date_format(end, "j M"),
        }
        return verdict

    if spent + verdict.estimate_minor > cap:
        verdict.allowed = False
        verdict.message = _(
            "That would take this workspace past its AI budget for the period "
            "(%(spent).2f of %(cap).2f USD used, and this needs "
            "about %(more).2f more). "
            "An owner or admin can raise it in Billing, or it resets on %(date)s."
        ) % {
            "spent": spent / 100,
            "cap": cap / 100,
            "more": verdict.estimate_minor / 100,
            "date": formats.date_format(end, "j M"),
        }

    return verdict


def assert_within_cap(*, organization: Any, estimate_minor: int = 0, feature: str = "") -> Verdict:
    """Raise ``SpendCapReached`` unless there is budget for this call.

    The one place the cap is enforced. It sits in ``ai.runner`` immediately
    before the provider call and after the estimate, so every agent in the
    product is covered by one check rather than by each remembering.
    """
    verdict = check(organization=organization, estimate_minor=estimate_minor)
    if not verdict.allowed:
        logger.warning(
            "ai_spend_cap_reached",
            organization_id=str(getattr(organization, "public_id", "")),
            feature=feature,
            cap_minor=verdict.cap_minor,
            spent_minor=verdict.spent_minor,
        )
        raise SpendCapReached(verdict)
    return verdict


__all__ = [
    "DEFAULT_CAP_MINOR",
    "MAX_OVERSHOOT_NOTE",
    "SpendCapReached",
    "Verdict",
    "assert_within_cap",
    "cap_minor_for",
    "check",
    "period_for",
    "spent_minor",
    "status",
]
