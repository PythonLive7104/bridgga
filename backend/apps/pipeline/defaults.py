"""The default nine-stage pipeline (PRD section 44).

Section 44 gives the nine stages verbatim. What it does not give -- and what
has to be decided here -- is which of them mean *qualified*, because section
8.8 makes qualified opportunities one of the only two numbers the product is
allowed to optimise for. Getting that line wrong moves the headline metric.

**The line is drawn at Qualified**, and everything past it counts too. The
reasoning is that qualification is a door, not a room: a deal in Negotiation
is a qualified opportunity whether or not anybody re-ticked a box on the way
through, and a count that dropped when a deal progressed would be absurd.

`New`, `Contacted` and `Engaged` do not count. That is the whole point of the
rule: a prospect who was emailed, or who replied once, is not yet a qualified
opportunity, and a product that counted them would be counting activity in a
sales word (section 8.8 again).

**The first three stages will look empty, and that is correct.** Campaigns do
not put anything in `New` or `Contacted` -- see ``opportunity_models`` for why
a pipeline is not a list of everyone emailed. They are there for the deals
that arrive another way: a referral, a phone call, an import. `Engaged` is
where a reply opens one.

The win probabilities are left unset rather than guessed. A seeded 10% is a
number the product invented about a customer's business, it will be used in a
weighted forecast, and section 8.9's rule is that an unmeasured thing is not
reported as measured. A team can set their own.
"""

from __future__ import annotations

from typing import Any

from apps.common.tenancy import tenant_context
from apps.pipeline.pipeline_models import Pipeline, Stage, StageKind

DEFAULT_PIPELINE_NAME = "Sales"

#: (name, kind, counts_as_qualified, what the stage means)
#:
#: The description is not decoration. A pipeline where two people disagree
#: about what "Qualified" means produces a forecast neither believes, and the
#: sentence is the cheapest possible intervention.
DEFAULT_STAGES: tuple[tuple[str, str, bool, str], ...] = (
    (
        "New",
        StageKind.OPEN,
        False,
        "Somebody worth approaching. Nothing has happened yet.",
    ),
    (
        "Contacted",
        StageKind.OPEN,
        False,
        "We have reached out and heard nothing back.",
    ),
    (
        "Engaged",
        StageKind.OPEN,
        False,
        "They replied. A conversation is open and nothing is qualified yet.",
    ),
    (
        "Qualified",
        StageKind.OPEN,
        True,
        "They have a need we serve, a budget, and somebody who can decide.",
    ),
    (
        "Meeting",
        StageKind.OPEN,
        True,
        "A call or demo is booked or has happened.",
    ),
    (
        "Proposal",
        StageKind.OPEN,
        True,
        "They have our numbers in writing.",
    ),
    (
        "Negotiation",
        StageKind.OPEN,
        True,
        "Terms are being argued about. The sale is likely.",
    ),
    (
        "Won",
        StageKind.WON,
        True,
        "Signed. Revenue starts here.",
    ),
    (
        "Lost",
        StageKind.LOST,
        False,
        "Over without a sale. Say why -- it is the most useful sentence in a CRM.",
    ),
)


def ensure_default_pipeline(*, organization: Any, created_by: Any = None) -> Pipeline:
    """The organization's default pipeline, creating it if it has none.

    Idempotent, and deliberately not a data migration or a signal on
    organization creation. A pipeline is nine rows that a customer will
    immediately edit; creating it lazily, the first time anything needs one,
    means an organization that never opens the CRM never acquires nine rows
    it did not ask for -- and means this is testable without a fixture.

    Existing stages are left exactly as they are. A customer who deleted
    `Contacted` and renamed `Won` must not find them restored because a
    reply arrived.
    """
    with tenant_context(organization=organization):
        existing = Pipeline.objects.filter(is_default=True).first()
        if existing is not None:
            return existing

        pipeline = Pipeline.objects.create(
            organization=organization,
            name=DEFAULT_PIPELINE_NAME,
            description="The default process, from first contact to a signature.",
            is_default=True,
            created_by=created_by if getattr(created_by, "pk", None) else None,
        )
        Stage.objects.bulk_create(
            [
                Stage(
                    organization=organization,
                    pipeline=pipeline,
                    name=name,
                    position=index,
                    kind=kind,
                    counts_as_qualified=qualified,
                    description=description,
                )
                for index, (name, kind, qualified, description) in enumerate(DEFAULT_STAGES)
            ]
        )
        return pipeline


def engaged_stage(pipeline: Pipeline) -> Any:
    """Where a reply-opened opportunity lands.

    The first open stage that is *not* qualifying, counted from the end --
    which on the default pipeline is `Engaged`, and on a custom one is
    whatever the last stage before qualification is.

    Derived rather than stored, and not simply "the stage named Engaged",
    because the name is the customer's to change. Falls back to the first
    open stage when every open stage qualifies, since dropping a fresh reply
    straight into a qualified stage would inflate the one metric section 8.8
    protects.
    """
    open_stages = list(pipeline.stages.filter(kind=StageKind.OPEN).order_by("position", "pk"))
    if not open_stages:
        return None
    unqualified = [stage for stage in open_stages if not stage.counts_as_qualified]
    return unqualified[-1] if unqualified else open_stages[0]


__all__ = [
    "DEFAULT_PIPELINE_NAME",
    "DEFAULT_STAGES",
    "engaged_stage",
    "ensure_default_pipeline",
]
