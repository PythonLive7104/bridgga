"""A campaign drafted from one sentence (PRD section 37).

Section 37 asks for a lot from a short brief: an ICP, target companies,
decision makers, buying signals, an outreach strategy, a campaign, a
sequence, objections and qualification questions. Most of those already exist
as features, so this module does not reproduce them. It produces the one
thing none of them produces -- a **plan** -- and then a human reads it, edits
it, and accepts it into a draft.

## The planner proposes criteria. The database finds the companies.

This is the decision the module turns on, and it is the opposite of what
section 37 literally asks for.

A model asked for "target companies" produces eight plausible names and a
contact at each, instantly and confidently. They come from training data:
some have been acquired, some renamed, some never existed, and none of them
is in this customer's workspace. The output *looks* exactly like research,
which is what makes it dangerous -- somebody would email them.

So ``PlanTargeting`` cannot express a company name. It expresses the filters
``apps.companies.search`` already takes, and the audience number on the plan
is a ``COUNT`` against the customer's own records. When that count is zero,
the plan says so, which is a useful finding: it means the idea is sound and
the database is empty, and the fix is discovery or an import rather than a
different campaign.

``verify()`` enforces this in code rather than trusting the prompt, because a
prompt is a request. Anything resembling an email address or a web domain in
the plan's prose is treated as an invented prospect and the plan is rejected.

## Nothing is created live

Section 37's last line is "user must approve before launch". ``plan()`` has no
side effects beyond the AI job ledger. ``accept()`` creates a **draft**
campaign and enrols nobody -- and 3.5's pre-launch panel still stands between
that draft and a single message.

``accept()`` takes a plan body rather than a job id, so a human can edit the
strategy and the copy before accepting. That is the point: the texts that end
up on the campaign should be ones a person approved, and an uneditable plan
would make the model the author of what gets sent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import structlog

from apps.ai.runner import run_prompt
from apps.ai.schemas import CampaignPlan
from apps.companies.search import ProspectFilters, search_companies

logger = structlog.get_logger(__name__)

#: The employee ranges the data model actually stores. A model that invents
#: "50-100" would produce a filter that matches nothing, silently.
VALID_EMPLOYEE_RANGES = frozenset(
    {"1-10", "11-50", "51-200", "201-500", "501-1000", "1000+"}
)

#: An address or a domain in the prose means the model named a prospect, which
#: is the one thing the plan is not allowed to contain.
INVENTED_CONTACT = re.compile(
    r"([\w.+-]+@[\w-]+\.[\w.]{2,}"
    r"|\b(?:https?://|www\.)[\w-]+\.[\w.]{2,}"
    r"|\b[\w-]{3,}\.(?:com|co|io|ai|net|org|ng|ke|gh|za)\b)",
    re.IGNORECASE,
)


@dataclass
class PlanVerdict:
    accepted: bool
    problems: list[str] = field(default_factory=list)

    @property
    def reason(self) -> str:
        return " ".join(self.problems)[:400]


def verify(plan: CampaignPlan) -> PlanVerdict:
    """Reject a plan that named a prospect or invented a filter value.

    Checked in code because the prompt's instruction not to name companies is
    a request. The failure it guards against is specific: a plan containing
    "reach out to paystack.com" reads as research and would be acted on.
    """
    problems: list[str] = []

    prose = " ".join(
        [
            plan.name,
            plan.strategy,
            plan.offer_name,
            plan.offer_description,
            *(step.subject for step in plan.sequence),
            *(step.body for step in plan.sequence),
            *(step.purpose for step in plan.sequence),
            *(o.objection for o in plan.objections),
            *(o.response for o in plan.objections),
            *plan.qualification_questions,
            *plan.assumptions,
            *plan.targeting.exclusions,
        ]
    )
    found = INVENTED_CONTACT.findall(prose)
    if found:
        problems.append(
            f"The plan names a specific company or address ({found[0]}), which "
            "it cannot know. The audience comes from your own records."
        )

    bad_ranges = [
        value
        for value in plan.targeting.employee_ranges
        if value not in VALID_EMPLOYEE_RANGES
    ]
    if bad_ranges:
        problems.append(
            f"Company size {', '.join(bad_ranges)} is not a size this product "
            "records, so it would match nothing."
        )

    positions = [step.position for step in plan.sequence]
    if sorted(positions) != list(range(1, len(positions) + 1)):
        problems.append("The sequence steps are not numbered from one without gaps.")

    first = next((step for step in plan.sequence if step.position == 1), None)
    if first is not None and first.delay_days:
        problems.append("The first message waits before sending, which is never intended.")

    for step in plan.sequence:
        if not step.subject.strip() or not step.body.strip():
            problems.append(f"Step {step.position} is missing a subject or a body.")

    return PlanVerdict(accepted=not problems, problems=problems)


def filters_for(plan: CampaignPlan) -> ProspectFilters:
    """The plan's targeting as a real prospect query.

    Invalid employee ranges are dropped rather than passed through: a filter
    value the database has never stored matches nothing, and an audience of
    zero for that reason would look like an empty database.
    """
    return ProspectFilters(
        countries=[code.upper()[:2] for code in plan.targeting.countries if code],
        industries=list(plan.targeting.industries),
        employee_ranges=[
            value for value in plan.targeting.employee_ranges if value in VALID_EMPLOYEE_RANGES
        ],
        technologies=list(plan.targeting.technologies),
        signals=[str(signal) for signal in plan.targeting.signals],
        # Only people who can actually be emailed: an audience estimate that
        # counts companies with no contact overstates what the campaign can
        # do, and the number exists to be trusted before a launch.
        contactable_only=True,
    )


def audience_estimate(*, organization: Any, plan: CampaignPlan) -> dict[str, Any]:
    """How many companies in *this* workspace match the plan.

    A count, from the customer's own records. The one number on the plan that
    is a fact rather than a proposal, and the reason the targeting is filters
    instead of a list of names.
    """
    filters = filters_for(plan)
    matching = search_companies(organization=organization, filters=filters).count()

    # The same query without the timing signals, so a zero can be explained:
    # "nobody matches" and "nobody matches *right now*" have different fixes.
    without_signals = matching
    if filters.signals:
        relaxed = ProspectFilters(
            countries=filters.countries,
            industries=filters.industries,
            employee_ranges=filters.employee_ranges,
            technologies=filters.technologies,
            contactable_only=True,
        )
        without_signals = search_companies(
            organization=organization, filters=relaxed
        ).count()

    note = ""
    if matching == 0 and without_signals == 0:
        note = (
            "Nothing in your workspace matches this targeting yet. The plan may "
            "still be right -- run discovery or import a list, then come back."
        )
    elif matching == 0:
        note = (
            f"{without_signals} companies match the targeting, but none has one of "
            "the buying signals this plan waits for. Launch without the signal "
            "filter, or wait for one to appear."
        )

    return {
        "matching": matching,
        "matching_without_signals": without_signals,
        "filters": {
            "countries": filters.countries,
            "industries": filters.industries,
            "employee_ranges": filters.employee_ranges,
            "technologies": filters.technologies,
            "signals": filters.signals,
        },
        "note": note,
    }


@dataclass
class Planned:
    """A plan, the audience it would reach, and whether it may be accepted."""

    plan: CampaignPlan | None
    audience: dict[str, Any] = field(default_factory=dict)
    accepted: bool = False
    problems: list[str] = field(default_factory=list)
    job: Any = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "plan": self.plan.model_dump(mode="json") if self.plan else None,
            "audience": self.audience,
            "usable": self.accepted,
            "problems": self.problems,
        }


def plan(
    *, organization: Any, brief: str, icp: Any = None, provider: Any = None
) -> Planned:
    """Draft a campaign from a sentence. Creates nothing.

    Raises nothing either: a model failure or a rejected plan comes back as
    ``usable: false`` with the reasons, because this is a screen somebody is
    waiting on and "the planner is unavailable" is a better answer than a
    stack trace.
    """
    from apps.intelligence.research_agents import build_seller_context

    brief = (brief or "").strip()
    if not brief:
        return Planned(plan=None, problems=["Describe the campaign you want."])

    try:
        result = run_prompt(
            organization=organization,
            prompt="campaign_plan",
            user_content=f"THE CAMPAIGN THEY WANT\n{brief}",
            cacheable_context=build_seller_context(organization=organization, icp=icp),
            feature="campaign_plan",
            provider=provider,
            # The brief is typed by the customer about their own business, not
            # scraped. Still fenced, because it reaches a model either way.
            untrusted=True,
        )
    except Exception as exc:
        logger.warning(
            "campaign_plan_failed",
            organization_id=str(organization.public_id),
            error=str(exc)[:200],
        )
        return Planned(plan=None, problems=[f"The planner could not run: {str(exc)[:180]}"])

    drafted = result.output
    verdict = verify(drafted)
    if not verdict.accepted:
        logger.info(
            "campaign_plan_rejected",
            organization_id=str(organization.public_id),
            problems=verdict.problems[:3],
        )
        return Planned(
            plan=drafted, problems=verdict.problems, accepted=False, job=result.job
        )

    return Planned(
        plan=drafted,
        audience=audience_estimate(organization=organization, plan=drafted),
        accepted=True,
        job=result.job,
    )


def accept(
    *, organization: Any, plan: CampaignPlan, user: Any = None, name: str = ""
) -> Any:
    """Turn an approved plan into a draft campaign.

    A **draft**: no mailbox attached, nobody enrolled, nothing scheduled.
    Section 37 requires approval before launch and 3.5's panel enforces it, so
    the most this may create is something that cannot send.
    """
    from apps.campaigns import services
    from apps.campaigns.models import Campaign, Offer

    verdict = verify(plan)
    if not verdict.accepted:
        raise services.CampaignError(verdict.reason)

    offer = None
    if plan.offer_name.strip():
        offer, _ = Offer.objects.get_or_create(
            organization=organization,
            name=plan.offer_name.strip()[:150],
            defaults={"description": plan.offer_description.strip()},
        )

    campaign = Campaign.objects.create(
        organization=organization,
        name=(name or plan.name).strip()[:200],
        created_by=user,
        countries=[code.upper()[:2] for code in plan.targeting.countries if code],
        industries=list(plan.targeting.industries),
    )

    for step in sorted(plan.sequence, key=lambda item: item.position):
        services.add_step(
            campaign=campaign,
            name=step.purpose[:120],
            subject=step.subject,
            body=step.body,
            delay_days=step.delay_days,
        )

    logger.info(
        "campaign_plan_accepted",
        organization_id=str(organization.public_id),
        campaign=str(campaign.public_id),
        steps=len(plan.sequence),
        offer=bool(offer),
    )
    return campaign


__all__ = [
    "INVENTED_CONTACT",
    "VALID_EMPLOYEE_RANGES",
    "PlanVerdict",
    "Planned",
    "accept",
    "audience_estimate",
    "filters_for",
    "plan",
    "verify",
]
