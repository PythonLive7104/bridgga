"""The activation funnel, from real data (PRD sections 89 and 116).

Section 89 lists ten steps from visitor to first customer. Until this phase
the dashboard printed those names as a static list with nothing behind them,
which Gate U flagged: a tester saw "First campaign / First reply / First
customer" and had no way to tell whether they had done it, whether the
product could tell, or whether the feature existed.

Three rules fix that.

## A step is reached, not reached, or unmeasurable -- and they look different

"Nobody has got here" and "we cannot see this step" are opposite statements.
``Step.state`` separates them and the screen renders them differently.

The first step is the example. Section 89 starts at *Visitor*, and the owner's
decision of 2026-10-10 rules out visitor data for ever. So the funnel's first
step is permanently ``unmeasurable`` and says why -- rather than showing 0,
which would read as "nobody has ever visited your site".

## The step after the last reached one is the one to do next

A funnel is only useful if it tells somebody what to do. ``next_step`` is the
first unreached, measurable step, with the sentence that says how. Steps
after it are not failures; they are not due yet, and colouring them red
teaches people to ignore the colour.

## A later step reached implies the earlier ones

Somebody who imported a list and sent a campaign never "found a prospect"
through discovery. Marking that step unreached while the one after it is
reached produces a funnel that is visibly wrong, and the usual fix -- hiding
the inconsistency -- hides real information. The steps are therefore
back-filled from the furthest one actually reached, and the fact that a step
was inferred rather than observed is recorded on it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from apps.analytics.metrics import NO_VISITOR_DATA
from apps.common.tenancy import tenant_context

REACHED = "reached"
NOT_REACHED = "not_reached"
UNMEASURABLE = "unmeasurable"


@dataclass
class Step:
    key: str
    label: str
    state: str = NOT_REACHED
    #: What to do to reach it. Empty once it is reached.
    how: str = ""
    #: Why it cannot be measured, where it cannot.
    note: str = ""
    #: True when the step was back-filled from a later one rather than
    #: observed. Recorded because "we inferred this" and "we saw this" are
    #: different, and somebody debugging their own funnel needs to know.
    inferred: bool = False
    #: Where in the product to go. Relative, so the API does not hardcode a
    #: frontend's routing.
    path: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "state": self.state,
            "how": self.how,
            "note": self.note,
            "inferred": self.inferred,
            "path": self.path,
        }


@dataclass
class Funnel:
    steps: list[Step] = field(default_factory=list)

    @property
    def reached(self) -> int:
        return sum(1 for step in self.steps if step.state == REACHED)

    @property
    def measurable(self) -> int:
        return sum(1 for step in self.steps if step.state != UNMEASURABLE)

    @property
    def next_step(self) -> Step | None:
        """The first unreached step that can be measured.

        None when everything measurable is done -- which is a real state and
        reads as "you have got all the way through", not as an error.
        """
        for step in self.steps:
            if step.state == NOT_REACHED:
                return step
        return None

    def as_dict(self) -> dict[str, Any]:
        nxt = self.next_step
        return {
            "steps": [step.as_dict() for step in self.steps],
            "reached": self.reached,
            # The denominator excludes the unmeasurable step, so "3 of 9"
            # never counts a step nobody can ever reach.
            "measurable": self.measurable,
            "next": nxt.as_dict() if nxt else None,
            "complete": nxt is None,
        }


def build(*, organization: Any) -> Funnel:
    """Section 89's funnel against what actually happened."""
    from apps.campaigns.models import ATTEMPTED_STATUSES, Campaign, Message
    from apps.intelligence.models import ICP
    from apps.leads.models import Lead
    from apps.meetings.models import Meeting, MeetingStatus
    from apps.messaging.conversation_models import InboundMessage
    from apps.organizations import onboarding as onboarding_state
    from apps.pipeline.models import Opportunity
    from apps.revenue.models import Customer

    with tenant_context(organization=organization):
        onboarding = onboarding_state.onboarding_state(organization)
        facts = {
            "signup": True,
            "onboarding": bool(getattr(onboarding, "complete", False)),
            "icp": ICP.objects.exists(),
            "prospect": Lead.objects.exists(),
            "campaign": Campaign.objects.exists()
            and Message.objects.filter(status__in=ATTEMPTED_STATUSES).exists(),
            "reply": InboundMessage.objects.filter(is_human=True).exists(),
            "qualified": Opportunity.objects.filter(qualified_at__isnull=False).exists(),
            "meeting": Meeting.objects.exclude(status=MeetingStatus.CANCELLED).exists(),
            "customer": Customer.objects.exists(),
        }

    steps = [
        Step(
            key="visitor",
            label="Visitor",
            state=UNMEASURABLE,
            note=NO_VISITOR_DATA,
        ),
        Step(key="signup", label="Signed up", how="", path="/dashboard"),
        Step(
            key="onboarding",
            label="Onboarding finished",
            how="Tell us about your company so the ICP has something to work from.",
            path="/onboarding",
        ),
        Step(
            key="icp",
            label="An ICP exists",
            how="Describe who you sell to. Everything downstream filters on it.",
            path="/icp",
        ),
        Step(
            key="prospect",
            label="Prospects found",
            how="Run a search or import a list.",
            path="/prospects",
        ),
        Step(
            key="campaign",
            label="A campaign has sent",
            how="Build a campaign and launch it. Nothing goes out until you do.",
            path="/campaigns",
        ),
        Step(
            key="reply",
            label="Somebody replied",
            how="Replies arrive on their own once a campaign is running.",
            path="/inbox",
        ),
        Step(
            key="qualified",
            label="A qualified opportunity",
            how="Move a deal into a stage you marked as qualifying.",
            path="/pipeline",
        ),
        Step(
            key="meeting",
            label="A meeting booked",
            how="Share a booking link, or add a meeting by hand.",
            path="/meetings",
        ),
        Step(
            key="customer",
            label="A paying customer",
            how="Record the agreed amount against a won opportunity.",
            path="/revenue",
        ),
    ]

    # Back-filled from the furthest step actually reached. Somebody who
    # imported a list never "found" a prospect through discovery, and a
    # funnel that says so while showing the campaign after it as done is
    # visibly wrong.
    furthest = -1
    for index, step in enumerate(steps):
        if facts.get(step.key):
            furthest = index

    for index, step in enumerate(steps):
        if step.state == UNMEASURABLE:
            continue
        if facts.get(step.key):
            step.state = REACHED
            step.how = ""
        elif index < furthest:
            step.state = REACHED
            step.inferred = True
            step.how = ""

    return Funnel(steps=steps)


__all__ = ["NOT_REACHED", "REACHED", "UNMEASURABLE", "Funnel", "Step", "build"]
