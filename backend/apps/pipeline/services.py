"""Opening, moving and closing opportunities (PRD section 44).

Every rule in ``opportunity_models``' docstring is enforced here, because a
model field cannot enforce a sequence of events. The three that matter:

* an opportunity is opened by a fact or a person, never by volume and never
  by a model;
* a move writes history and stamps qualification the first time it happens;
* a stage cannot be deleted out from under the work in it.

Nothing in this module sends anything, and nothing in it asks a model
anything. A CRM that quietly emails on a stage change is a CRM that sends
mail nobody wrote.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import structlog
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from apps.audit.services import record_audit
from apps.common.tenancy import tenant_context
from apps.pipeline.defaults import engaged_stage, ensure_default_pipeline
from apps.pipeline.models import (
    Opportunity,
    OpportunitySource,
    Pipeline,
    Stage,
    StageChange,
    StageKind,
    Task,
)

logger = structlog.get_logger(__name__)


class PipelineError(Exception):
    """A rule about the pipeline was broken. Carries a sentence for a user."""


# --------------------------------------------------------------------------- #
# Stages
# --------------------------------------------------------------------------- #


def add_stage(
    *,
    pipeline: Pipeline,
    name: str,
    kind: str = StageKind.OPEN,
    counts_as_qualified: bool = False,
    win_probability: int | None = None,
    description: str = "",
    position: int | None = None,
) -> Stage:
    """Append a stage, or insert it at ``position``."""
    with tenant_context(organization=pipeline.organization):
        if position is None:
            last = pipeline.stages.order_by("-position").first()
            position = (last.position + 1) if last is not None else 0
        else:
            # Shift everything from here right, so an insert does not land
            # two columns on the same position -- a board then orders them
            # by primary key and the drag looks like it did nothing.
            pipeline.stages.filter(position__gte=position).update(position=F("position") + 1)

        return Stage.objects.create(
            organization=pipeline.organization,
            pipeline=pipeline,
            name=name.strip()[:80],
            position=position,
            kind=kind,
            counts_as_qualified=counts_as_qualified,
            win_probability=win_probability,
            description=description[:300],
        )


def reorder_stages(*, pipeline: Pipeline, stage_ids: list[Any]) -> list[Stage]:
    """Set the left-to-right order from a list of stage public ids.

    Every stage of the pipeline must appear exactly once. A partial reorder
    is refused rather than applied, because the half that was not listed
    would silently keep positions that now collide -- and a board with two
    columns at position 3 orders itself by primary key, which looks like the
    drag did nothing.
    """
    with tenant_context(organization=pipeline.organization):
        stages = {str(stage.public_id): stage for stage in pipeline.stages.all()}
        wanted = [str(value) for value in stage_ids]

        if sorted(wanted) != sorted(stages):
            missing = sorted(set(stages) - set(wanted))
            unknown = sorted(set(wanted) - set(stages))
            raise PipelineError(
                "A reorder must list every stage of this pipeline exactly once. "
                + (f"Missing: {len(missing)}. " if missing else "")
                + (f"Not in this pipeline: {len(unknown)}." if unknown else "")
            )

        ordered: list[Stage] = []
        for index, public_id in enumerate(wanted):
            stage = stages[public_id]
            stage.position = index
            ordered.append(stage)
        Stage.objects.bulk_update(ordered, ["position"])
        return ordered


def delete_stage(*, stage: Stage, move_to: Stage | None = None, actor: Any = None) -> int:
    """Remove a stage, moving its opportunities first.

    Refused while opportunities are in it and no destination was given. The
    alternative -- deleting anyway and letting the rows cascade or dangle --
    loses deals, and a sales team losing a deal to a configuration change is
    the kind of thing that ends a trial.

    Also refused if it is the last stage of its kind that the pipeline needs:
    with no won stage there is no way to record a sale.
    """
    pipeline = stage.pipeline
    with tenant_context(organization=stage.organization):
        held = Opportunity.objects.filter(stage=stage).count()
        if held and move_to is None:
            raise PipelineError(
                ngettext(
                    "%(count)d opportunity is in '%(stage)s'. Choose a stage to move them "
                    "to first.",
                    "%(count)d opportunities are in '%(stage)s'. Choose a stage to move "
                    "them to first.",
                    held,
                )
                % {"count": held, "stage": stage.name}
            )
        if move_to is not None and move_to.pipeline_id != pipeline.pk:
            raise PipelineError("Opportunities can only be moved within the same pipeline.")
        if move_to is not None and move_to.pk == stage.pk:
            raise PipelineError("A stage cannot be moved into itself.")

        if stage.kind == StageKind.WON:
            others = pipeline.stages.filter(kind=StageKind.WON).exclude(pk=stage.pk)
            if not others.exists():
                raise PipelineError(
                    "This is the only stage where a deal can be won. Add another "
                    "before removing it, or there is no way to record a sale."
                )

        moved = 0
        if held and move_to is not None:
            for opportunity in Opportunity.objects.filter(stage=stage).select_related("stage"):
                move(opportunity=opportunity, to_stage=move_to, actor=actor, note="Stage removed.")
                moved += 1

        record_audit(
            organization=stage.organization,
            action="pipeline.stage_deleted",
            actor=actor,
            target=pipeline,
            metadata={"stage": stage.name, "moved": moved},
        )
        stage.delete()
        return moved


# --------------------------------------------------------------------------- #
# Opening an opportunity
# --------------------------------------------------------------------------- #


@dataclass
class Opened:
    opportunity: Opportunity | None = None
    created: bool = False
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.opportunity is not None


def open_opportunity(
    *,
    organization: Any,
    company: Any,
    person: Any = None,
    title: str = "",
    pipeline: Pipeline | None = None,
    stage: Stage | None = None,
    source: str = OpportunitySource.MANUAL,
    campaign: Any = None,
    conversation: Any = None,
    lead: Any = None,
    owner: Any = None,
    created_by: Any = None,
    value_minor: int | None = None,
    currency: str = "",
    expected_close_on: Any = None,
    at: Any = None,
) -> Opened:
    """Create an opportunity, or return the open one that already exists.

    Returns rather than raises on the duplicate, because both callers want
    the same thing: the auto-open path on a second reply wants the existing
    card, and a person clicking "add to pipeline" on a thread already in the
    pipeline wants to be shown it rather than told off.
    """
    pipeline = pipeline or ensure_default_pipeline(organization=organization)
    now = at or timezone.now()

    with tenant_context(organization=organization):
        if person is not None:
            existing = (
                Opportunity.objects.filter(person=person, pipeline=pipeline, closed_at__isnull=True)
                .select_related("stage")
                .first()
            )
            if existing is not None:
                return Opened(
                    opportunity=existing,
                    created=False,
                    reason="There is already an open opportunity with this person.",
                )

        landing = stage or pipeline.first_stage()
        if landing is None:
            raise PipelineError(
                _("'%(pipeline)s' has no open stage to put an opportunity in.")
                % {"pipeline": pipeline.name}
            )

        with transaction.atomic():
            opportunity = Opportunity.objects.create(
                organization=organization,
                pipeline=pipeline,
                stage=landing,
                company=company,
                person=person,
                title=(title or _default_title(company=company, person=person))[:200],
                source=source,
                campaign=campaign,
                conversation=conversation,
                lead=lead,
                owner=owner if getattr(owner, "pk", None) else None,
                created_by=created_by if getattr(created_by, "pk", None) else None,
                value_minor=value_minor,
                currency=(currency or "").upper()[:3],
                expected_close_on=expected_close_on,
                last_activity_at=now,
            )
            # The first entry is a move from nowhere, recorded like any
            # other: a history that starts at the second move cannot say how
            # long the deal spent in the stage it was created in.
            StageChange.objects.create(
                organization=organization,
                opportunity=opportunity,
                from_stage=None,
                to_stage=landing,
                to_stage_name=landing.name,
                by=created_by if getattr(created_by, "pk", None) else None,
                note="Opened.",
                at=now,
            )
            if landing.counts_as_qualified:
                opportunity.qualified_at = now
                opportunity.save(update_fields=["qualified_at", "updated_at"])

    record_audit(
        organization=organization,
        action="pipeline.opportunity_opened",
        actor=created_by,
        target=opportunity,
        metadata={"source": source, "stage": landing.name},
    )
    logger.info(
        "opportunity_opened",
        organization_id=str(organization.public_id),
        source=source,
        stage=landing.name,
    )
    return Opened(opportunity=opportunity, created=True)


def _default_title(*, company: Any, person: Any = None) -> str:
    """A title somebody would have typed.

    The company's name, because that is what a salesperson calls the deal.
    Not "Opportunity #41", which is what a database would call it.
    """
    name = getattr(company, "name", "") or getattr(company, "domain", "") or "New opportunity"
    return str(name)


def open_from_reply(*, inbound: Any) -> Opened:
    """Open an opportunity because a person wrote back.

    Called after a reply is stored and its effects applied. The fact it rests
    on is the same one that stops a sequence: a human wrote, and the thread
    was matched. Deliberately **not** called for a machine reply -- an
    out-of-office is not somebody engaging -- and deliberately not dependent
    on the reply's section 42 label, which is a reading rather than a fact
    (ADR 0020).

    Never raises. A pipeline problem must not take down reply ingestion.
    """
    if not getattr(inbound, "is_human", False):
        return Opened(reason="An automatic reply is not somebody engaging.")
    if inbound.person_id is None:
        return Opened(reason="The sender is not anybody we have a record of.")
    if inbound.person.company_id is None:
        return Opened(reason="The sender is not attached to a company.")

    organization = inbound.organization
    try:
        pipeline = ensure_default_pipeline(organization=organization)
        landing = engaged_stage(pipeline)
        conversation = inbound.conversation
        return open_opportunity(
            organization=organization,
            company=inbound.person.company,
            person=inbound.person,
            pipeline=pipeline,
            stage=landing,
            source=OpportunitySource.REPLY,
            campaign=getattr(conversation, "campaign", None),
            conversation=conversation,
            lead=_lead_for(organization=organization, person=inbound.person),
            owner=getattr(conversation, "owner", None),
            at=inbound.received_at,
        )
    except Exception as exc:  # a CRM problem is not an ingestion problem
        logger.warning(
            "opportunity_not_opened",
            organization_id=str(organization.public_id),
            error=f"{type(exc).__name__}: {exc}"[:200],
        )
        return Opened(reason=f"{type(exc).__name__}: {exc}"[:200])


def _lead_for(*, organization: Any, person: Any) -> Any:
    from apps.leads.models import Lead

    return (
        Lead.all_objects.filter(organization=organization, person=person).order_by("-score").first()
    )


# --------------------------------------------------------------------------- #
# Moving and closing
# --------------------------------------------------------------------------- #


def move(
    *,
    opportunity: Opportunity,
    to_stage: Stage,
    actor: Any = None,
    note: str = "",
    at: Any = None,
) -> Opportunity:
    """Move an opportunity to a stage, writing the history.

    Three things happen together or not at all: the stage changes, the move
    is recorded, and qualification is stamped the first time it applies. A
    partial version of that -- the card moved, the history silent -- is how a
    CRM becomes unauditable.

    Moving to a closed stage closes the opportunity. Moving back out of one
    reopens it, which is a real thing teams do and a thing a product that
    refuses looks broken for.
    """
    if to_stage.pipeline_id != opportunity.pipeline_id:
        raise PipelineError(
            "That stage belongs to a different pipeline. Move the opportunity "
            "to the other pipeline first."
        )

    now = at or timezone.now()
    previous = opportunity.stage

    if previous.pk == to_stage.pk:
        return opportunity

    with tenant_context(organization=opportunity.organization), transaction.atomic():
        fields = ["stage", "last_activity_at", "updated_at"]
        opportunity.stage = to_stage
        opportunity.last_activity_at = now

        if to_stage.counts_as_qualified and opportunity.qualified_at is None:
            # First time only. Never cleared on the way back out -- a
            # historical claim that changes when a card is dragged is a
            # claim no report can use twice.
            opportunity.qualified_at = now
            fields.append("qualified_at")

        if to_stage.kind in {StageKind.WON, StageKind.LOST}:
            opportunity.closed_at = now
            fields.append("closed_at")
        elif opportunity.closed_at is not None:
            opportunity.closed_at = None
            opportunity.close_reason = ""
            fields += ["closed_at", "close_reason"]

        opportunity.save(update_fields=fields)

        StageChange.objects.create(
            organization=opportunity.organization,
            opportunity=opportunity,
            from_stage=previous,
            to_stage=to_stage,
            to_stage_name=to_stage.name,
            by=actor if getattr(actor, "pk", None) else None,
            note=note[:300],
            at=now,
        )

    if to_stage.kind == StageKind.WON:
        from apps.notifications.models import Kind
        from apps.notifications.service import notify

        notify(
            organization=opportunity.organization,
            kind=Kind.OPPORTUNITY,
            code="deal.won",
            params={"title": opportunity.title},
            link="/opportunities",
            dedupe_key=f"won:{opportunity.public_id}",
        )

    record_audit(
        organization=opportunity.organization,
        action="pipeline.opportunity_moved",
        actor=actor,
        target=opportunity,
        metadata={"from": previous.name, "to": to_stage.name, "note": note[:120]},
    )
    return opportunity


def close(
    *,
    opportunity: Opportunity,
    won: bool,
    reason: str = "",
    actor: Any = None,
    at: Any = None,
) -> Opportunity:
    """Win or lose a deal, into whichever stage of that kind the pipeline has.

    A lost deal with no reason is accepted rather than refused -- a required
    field here produces "n/a" four hundred times -- but the API asks for one,
    because the reason a deal died is the most useful sentence in a CRM.
    """
    pipeline = opportunity.pipeline
    target = pipeline.won_stage() if won else pipeline.lost_stage()
    if target is None:
        raise PipelineError(
            (
                _("'%(pipeline)s' has no stage for a won deal.")
                if won
                else _("'%(pipeline)s' has no stage for a lost deal.")
            )
            % {"pipeline": pipeline.name}
        )

    moved = move(opportunity=opportunity, to_stage=target, actor=actor, note=reason, at=at)
    if reason:
        moved.close_reason = reason[:300]
        moved.save(update_fields=["close_reason", "updated_at"])
    return moved


def reassign(*, opportunity: Opportunity, owner: Any, actor: Any = None) -> Opportunity:
    """Hand a deal to somebody, or to nobody."""
    opportunity.owner = owner if getattr(owner, "pk", None) else None
    opportunity.save(update_fields=["owner", "updated_at"])
    record_audit(
        organization=opportunity.organization,
        action="pipeline.opportunity_reassigned",
        actor=actor,
        target=opportunity,
        metadata={"owner": getattr(owner, "email", "") or "nobody"},
    )
    return opportunity


# --------------------------------------------------------------------------- #
# Tasks
# --------------------------------------------------------------------------- #


def add_task(
    *,
    organization: Any,
    title: str,
    opportunity: Opportunity | None = None,
    conversation: Any = None,
    details: str = "",
    due_on: Any = None,
    assignee: Any = None,
    created_by: Any = None,
) -> Task:
    """Note something somebody said they would do.

    Defaults the assignee to whoever created it. A task with no owner is a
    task nobody does, and the overwhelmingly common case is a person writing
    down their own next step.
    """
    if opportunity is None and conversation is None:
        raise PipelineError("A task has to be about an opportunity or a conversation.")

    with tenant_context(organization=organization):
        return Task.objects.create(
            organization=organization,
            opportunity=opportunity,
            conversation=conversation,
            title=title.strip()[:200],
            details=details,
            due_on=due_on,
            assignee=(
                assignee
                if getattr(assignee, "pk", None)
                else (created_by if getattr(created_by, "pk", None) else None)
            ),
            created_by=created_by if getattr(created_by, "pk", None) else None,
        )


__all__ = [
    "Opened",
    "PipelineError",
    "add_stage",
    "add_task",
    "close",
    "delete_stage",
    "move",
    "open_from_reply",
    "open_opportunity",
    "reassign",
    "reorder_stages",
]
