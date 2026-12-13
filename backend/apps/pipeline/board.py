"""The board, and the totals on it (PRD sections 44, 46 and 116).

Two readers, one query each.

**The kanban** needs every stage, including the empty ones -- a column that
disappears when the last card leaves it makes a board that reshapes itself,
and a stage nobody can drag into is a stage nobody uses.

**The totals** are where section 8.8 bites. The largest number on a pipeline
screen is what the team optimises, so it had better not be a count of cards.
``StageSummary`` therefore leads with value and qualified count, and the raw
card count is there without being the headline.

## A total across currencies is not a number

ADR 0005 keeps money as minor units plus a currency, and this product ships
to markets using twelve of them. 400,000 NGN plus 400 USD is not 400,400 of
anything. So every total here is **per currency**, and a mixed pipeline
reports several totals rather than one wrong one. Converting would need a
rate, a date and a decision about which, none of which the product has.

## An unsized deal is not a deal worth nothing

``value_minor`` is nullable on purpose. Deals with no figure are counted and
named separately, because a pipeline reported as "worth 2.4m" when half the
cards have no number is a forecast built on a hole.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from django.db.models import Count, F, Q, Sum

from apps.common.tenancy import tenant_context
from apps.pipeline import names
from apps.pipeline.models import Opportunity, Pipeline, Stage, StageKind


@dataclass
class Money:
    """One currency's worth of something."""

    currency: str
    minor: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {"currency": self.currency, "minor": self.minor}


@dataclass
class StageSummary:
    """One column: what is in it, and what it is worth."""

    stage: Stage
    opportunities: list[Opportunity] = field(default_factory=list)
    count: int = 0
    #: One entry per currency present. Never summed together -- see above.
    value: list[Money] = field(default_factory=list)
    #: Cards with no figure on them. Named rather than treated as zero.
    unsized: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.stage.public_id),
            "name": names.stage_name(self.stage.name),
            "kind": self.stage.kind,
            "position": self.stage.position,
            "counts_as_qualified": self.stage.counts_as_qualified,
            "win_probability": self.stage.win_probability,
            "description": names.stage_description(self.stage.description),
            "count": self.count,
            "value": [item.as_dict() for item in self.value],
            "unsized": self.unsized,
        }


@dataclass
class Board:
    """A pipeline as its columns, plus the totals that may honestly be shown."""

    pipeline: Pipeline
    stages: list[StageSummary] = field(default_factory=list)

    # --- the numbers section 8.8 allows as headlines ---------------------

    @property
    def open_count(self) -> int:
        return sum(s.count for s in self.stages if s.stage.kind == StageKind.OPEN)

    @property
    def qualified_count(self) -> int:
        """Open opportunities sitting in a qualifying stage.

        The board's number, so it answers "how many qualified deals are live
        right now?". Closed ones are excluded even though `Won` is a
        qualifying stage: a signed deal is a customer, and counting it here
        would inflate the live pipeline with every sale ever made -- a
        number that only goes up and tells a team nothing about this week.

        The campaign reports ask a different question -- how many *ever*
        reached qualification, which no later move retracts -- and get it
        from ``qualified_at`` instead.
        """
        return sum(
            s.count
            for s in self.stages
            if s.stage.counts_as_qualified and s.stage.kind == StageKind.OPEN
        )

    @property
    def open_value(self) -> list[Money]:
        return _merge(s.value for s in self.stages if s.stage.kind == StageKind.OPEN)

    @property
    def unsized(self) -> int:
        return sum(s.unsized for s in self.stages if s.stage.kind == StageKind.OPEN)

    @property
    def measures_value(self) -> bool:
        """Whether a pipeline value may be shown at all.

        False when nothing open carries a figure. The honest display is then
        "no deals have been sized" rather than a total of zero, which reads
        as a pipeline worth nothing (section 8.9, ADR 0009).
        """
        return bool(self.open_value)

    def as_dict(self) -> dict[str, Any]:
        return {
            "pipeline": {
                "id": str(self.pipeline.public_id),
                "name": names.pipeline_name(self.pipeline.name),
                "description": names.pipeline_description(self.pipeline.description),
                "is_default": self.pipeline.is_default,
                # Reported, because a pipeline where nothing qualifies makes
                # the product's headline metric unavailable rather than zero,
                # and the screen has to be able to say which.
                "qualifies_anywhere": any(s.stage.counts_as_qualified for s in self.stages),
            },
            "stages": [summary.as_dict() for summary in self.stages],
            "totals": {
                "open": self.open_count,
                "qualified": self.qualified_count,
                "value": [item.as_dict() for item in self.open_value],
                "unsized": self.unsized,
                "measures_value": self.measures_value,
            },
        }


def _merge(groups: Any) -> list[Money]:
    """Add up per-currency totals without ever crossing currencies."""
    totals: dict[str, int] = defaultdict(int)
    for group in groups:
        for item in group:
            totals[item.currency] += item.minor
    return [Money(currency=code, minor=total) for code, total in sorted(totals.items())]


def build(
    *,
    organization: Any,
    pipeline: Pipeline,
    owner: Any = None,
    include_closed: bool = False,
    cards_per_stage: int = 50,
) -> Board:
    """The whole board in two queries.

    Closed stages are included as columns but their cards are left out by
    default: Won and Lost accumulate for ever, and a board that loads every
    deal ever closed gets slower every month until somebody calls it broken.
    The counts and totals are still exact, because they are aggregated in
    the database rather than counted from the cards returned.
    """
    with tenant_context(organization=organization):
        stages = list(pipeline.stages.order_by("position", "pk"))

        scoped = Opportunity.objects.filter(pipeline=pipeline)
        if owner is not None:
            scoped = scoped.filter(owner=owner)
        # The aggregates below always see every opportunity, closed ones
        # included: a Won column showing no count because its cards were not
        # loaded would report a team's best month as an empty board.
        aggregates = {
            row["stage_id"]: row
            for row in scoped.values("stage_id").annotate(
                total=Count("pk"),
                unsized=Count("pk", filter=Q(value_minor__isnull=True)),
            )
        }
        by_currency: dict[int, list[Money]] = defaultdict(list)
        for row in (
            scoped.filter(value_minor__isnull=False)
            .values("stage_id", "currency")
            .annotate(total=Sum("value_minor"))
        ):
            by_currency[row["stage_id"]].append(
                Money(currency=row["currency"], minor=int(row["total"] or 0))
            )

        cards = defaultdict(list)
        card_query = scoped.select_related("company", "person", "owner", "stage")
        if not include_closed:
            card_query = card_query.filter(closed_at__isnull=True)
        for opportunity in card_query.order_by("stage__position", "-last_activity_at", "-pk"):
            bucket = cards[opportunity.stage_id]
            if len(bucket) < cards_per_stage:
                bucket.append(opportunity)

        board = Board(pipeline=pipeline)
        for stage in stages:
            row = aggregates.get(stage.pk, {})
            board.stages.append(
                StageSummary(
                    stage=stage,
                    opportunities=cards.get(stage.pk, []),
                    count=int(row.get("total", 0) or 0),
                    unsized=int(row.get("unsized", 0) or 0),
                    value=sorted(by_currency.get(stage.pk, []), key=lambda m: m.currency),
                )
            )
        return board


# --------------------------------------------------------------------------- #
# What the rest of the product asks the CRM
# --------------------------------------------------------------------------- #


def stage_for_person(*, organization: Any, person: Any) -> dict[str, Any]:
    """Where this person stands in the pipeline, for the unified inbox.

    Section 43 asks for a CRM stage beside every thread. Until this phase the
    honest answer was that no pipeline existed and ``briefing.crm_stage``
    said so by name. Now there is one, and the answer is either a stage or
    "not in the pipeline" -- which is a real state, not a missing feature,
    and reads differently.
    """
    with tenant_context(organization=organization):
        # An open deal outranks a closed one, then most recently touched.
        # `closed_at` descending with nulls first puts the open ones at the
        # top; ordering on `closed_at__isnull` is not a thing Django allows.
        opportunity = (
            Opportunity.objects.filter(person=person)
            .select_related("stage", "pipeline", "owner")
            .order_by(F("closed_at").desc(nulls_first=True), "-last_activity_at")
            .first()
        )
        if opportunity is None:
            return {
                "in_pipeline": False,
                "stage": None,
                "pipeline": None,
                "opportunity_id": None,
                "is_qualified": False,
                "owner": None,
            }
        return {
            "in_pipeline": True,
            "stage": names.stage_name(opportunity.stage.name),
            "stage_kind": opportunity.stage.kind,
            "pipeline": names.pipeline_name(opportunity.pipeline.name),
            "opportunity_id": str(opportunity.public_id),
            "is_qualified": opportunity.stage.counts_as_qualified,
            "was_ever_qualified": opportunity.was_ever_qualified,
            "is_open": opportunity.is_open,
            "owner": getattr(opportunity.owner, "email", None),
        }


def qualified_enrollments(*, organization: Any, enrollment_ids: list[int]) -> set[int]:
    """Which of these enrolments produced a qualified opportunity.

    The join section 8.10 deferred and 3.3h left a hole for: an experiment
    arm can only be compared on qualified opportunities once something
    records qualification, and this is that something.

    Keyed on ``qualified_at`` rather than the current stage, because an arm's
    historical result must not change when somebody drags a card today.
    """
    from apps.campaigns.models import Enrollment

    if not enrollment_ids:
        return set()

    with tenant_context(organization=organization):
        pairs = Enrollment.objects.filter(pk__in=enrollment_ids).values_list("pk", "person_id")
        by_person: dict[int, list[int]] = defaultdict(list)
        for enrollment_id, person_id in pairs:
            if person_id is not None:
                by_person[person_id].append(enrollment_id)

        if not by_person:
            return set()

        qualified_people = set(
            Opportunity.objects.filter(
                person_id__in=by_person, qualified_at__isnull=False
            ).values_list("person_id", flat=True)
        )
        return {
            enrollment_id
            for person_id in qualified_people
            for enrollment_id in by_person[person_id]
        }


__all__ = [
    "Board",
    "Money",
    "StageSummary",
    "build",
    "qualified_enrollments",
    "stage_for_person",
]
