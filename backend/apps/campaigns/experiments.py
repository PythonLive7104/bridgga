"""Reading an experiment (PRD sections 8.8, 8.9 and 8.10).

This module is where three rules collide, and the collision is the design.

**Section 8.10** wants to know which segment, offer and message produced
qualified replies, demos and paid conversions.

**Section 8.8** forbids message volume as a headline number. Volume is a
diagnostic.

**Section 8.9** forbids presenting an unmeasured thing as a zero.

When this module was written, none of the four outcomes had a source. The
only number it could compute was how many messages went out -- which is
exactly the number section 8.8 says must not lead.

The resolution was not to show the number it had. It was to report each
outcome as **unavailable, naming what would make it available**, and to
refuse to name a winning arm while the metric that would decide it had no
data. ``summarise()`` says "nothing can be concluded yet" and why, rather
than ranking four arms by how much mail they sent -- a leaderboard rewarding
whichever arm got the biggest audience.

All four have arrived since: replies in 3.8, qualified opportunities in 4.2,
booked meetings in 4.3 and paying customers in 4.4. ``available_outcomes()``
still checks each one rather than returning True, and that is deliberate. An
organization that has never signed a deal has no source for the last column,
and a zero there would say "nothing converted" when it means "nothing has
happened yet". The machinery is the point, and it stays: the next outcome
anybody adds arrives with it already working.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from apps.campaigns.models import ATTEMPTED_STATUSES, Enrollment, EnrollmentStatus, Message
from apps.meetings.models import Meeting, MeetingStatus
from apps.pipeline import board as pipeline_board
from apps.pipeline.models import Opportunity
from apps.revenue import attribution
from apps.revenue.models import Deal

#: Meeting statuses the `demo` column counts: every one where a booking was
#: made and not undone. A meeting awaiting its outcome counts, because the
#: column counts bookings and nobody has said it did not happen; a cancelled
#: one does not, because it was unbooked.
COUNTED_MEETING_STATUSES = frozenset(
    {
        MeetingStatus.SCHEDULED,
        MeetingStatus.AWAITING_OUTCOME,
        MeetingStatus.HELD,
        MeetingStatus.NO_SHOW,
    }
)

#: Below this many messages in an arm, a difference between arms is noise.
#: Thirty is not a significance test -- it is the floor under which one is not
#: worth running. The label is computed from this, never chosen by whoever is
#: reporting (section 8.10).
MIN_SAMPLE_PER_ARM = 30


#: Each outcome, and what has to exist before it means anything. The build
#: phase is named so that a reader knows whether "unavailable" is a bug or a
#: roadmap item.
OUTCOME_SOURCES: dict[str, str] = {
    "replied": "automatic reply detection (section 42, Phase 3.8)",
    "qualified": "the CRM pipeline (section 44, Phase 4.2)",
    # Named precisely, because booked and held are different numbers and
    # only one of them is a fact the platform observed. A meeting nobody
    # has marked yet is counted here: it was booked, which is what the
    # column says.
    "demo": "meetings booked (section 45, Phase 4.3)",
    # A signed deal, not an invoice and not a hope. The chain is section
    # 46's: a person, an opportunity, a deal.
    "paid": "signed deals (section 46, Phase 4.4)",
}


def available_outcomes() -> dict[str, bool]:
    """Which outcome metrics have a live source.

    Deliberately a function rather than a constant: it is the one thing to
    change as each phase lands, and a function is harder to copy into a
    template than a dict literal is.

    ``replied`` counts enrolments a human or a sync has actually marked. It
    is reported as unavailable while nothing feeds it, because a column of
    zeros would read as "nobody replied" when it means "we were not
    listening" -- and those are opposite conclusions.
    """
    return {
        "replied": Enrollment.all_objects.filter(status=EnrollmentStatus.REPLIED).exists(),
        # Live from 4.2. Still a liveness check rather than a constant True:
        # an organization whose pipeline marks no stage as qualifying has no
        # source for this number, and reporting zero for them would say
        # "nothing qualified" about a measurement nobody takes.
        "qualified": Opportunity.all_objects.filter(qualified_at__isnull=False).exists(),
        # Live from 4.3. A cancelled meeting does not count -- it was
        # unbooked -- but one awaiting its outcome does, because it
        # happened as far as anybody knows and the column counts bookings.
        "demo": Meeting.all_objects.filter(status__in=COUNTED_MEETING_STATUSES).exists(),
        # Live from 4.4. A deal with no opportunity has no person behind it
        # and so cannot reach an arm -- it is real revenue and it is not
        # this campaign's, which is exactly what the unattributed row in
        # the revenue report is for.
        "paid": Deal.all_objects.filter(opportunity__person__isnull=False).exists(),
    }


@dataclass
class ArmResult:
    """One (segment, offer, variant) combination, and what is known about it."""

    segment: str
    offer: str
    variant: str
    #: Messages actually attempted. A diagnostic, never the headline.
    sent: int = 0
    #: ``None`` means no source, not zero. Section 8.9.
    replied: int | None = None
    qualified: int | None = None
    demo: int | None = None
    paid: int | None = None

    @property
    def directional(self) -> bool:
        """Whether this arm is too small for a difference to mean anything."""
        return self.sent < MIN_SAMPLE_PER_ARM

    @property
    def label(self) -> str:
        parts = [self.segment or "any segment", self.offer or "no offer"]
        if self.variant:
            parts.append(self.variant)
        return " / ".join(parts)

    def rate(self, outcome: str) -> float | None:
        """The outcome rate, or ``None`` when the outcome has no source.

        Also ``None`` when nothing was sent: zero out of zero is not zero
        per cent, it is undefined, and rendering 0.0% would invite a
        comparison against arms that actually ran.
        """
        value = getattr(self, outcome)
        if value is None or not self.sent:
            return None
        return value / self.sent

    def as_dict(self) -> dict[str, Any]:
        return {
            "segment": self.segment,
            "offer": self.offer,
            "variant": self.variant,
            "label": self.label,
            "sent": self.sent,
            "directional": self.directional,
            "outcomes": {
                outcome: {"count": getattr(self, outcome), "rate": self.rate(outcome)}
                for outcome in OUTCOME_SOURCES
            },
        }


@dataclass
class ExperimentReport:
    """Every arm, plus what may honestly be said about them together."""

    arms: list[ArmResult] = field(default_factory=list)
    available: dict[str, bool] = field(default_factory=dict)

    @property
    def total_sent(self) -> int:
        return sum(arm.sent for arm in self.arms)

    @property
    def measurable(self) -> list[str]:
        return [outcome for outcome, live in self.available.items() if live]

    @property
    def primary_metric(self) -> str:
        """The best outcome that has a source.

        Ordered by how close it sits to revenue, because that is the order
        section 8.8 cares about: a paid conversion outranks a demo, which
        outranks a reply.
        """
        for outcome in ("paid", "demo", "qualified", "replied"):
            if self.available.get(outcome):
                return outcome
        return ""

    def ranked(self) -> list[ArmResult]:
        """Arms best-first by the primary metric, or by label if there is none.

        **Never ranked by ``sent``.** Sorting by volume would produce a
        leaderboard in which the winning arm is the one that was given the
        largest audience, and somebody would act on it. Section 8.8.

        With no metric the order is alphabetical by label: arbitrary, but
        *stably* arbitrary, and visibly unrelated to performance. The first
        version of this returned the arms in whatever order the database
        handed the rows over, which meant two runs could disagree -- and a
        caller could not tell an arbitrary order from a meaningful one.
        """
        metric = self.primary_metric
        if not metric:
            return sorted(self.arms, key=lambda arm: arm.label)
        return sorted(
            self.arms,
            key=lambda arm: (arm.rate(metric) is not None, arm.rate(metric) or 0.0),
            reverse=True,
        )

    def summarise(self) -> str:
        """What can honestly be concluded, in a sentence.

        This is the string a screen shows instead of a winner, and it is the
        point of the module: an experiment with no outcome data has a
        finding, and the finding is "ask again later".
        """
        if not self.arms:
            return "No messages have been sent under an experiment arm yet."

        metric = self.primary_metric
        if not metric:
            missing = ", ".join(OUTCOME_SOURCES[outcome] for outcome in OUTCOME_SOURCES)
            return (
                f"{self.total_sent} message(s) across {len(self.arms)} arm(s). "
                "No arm can be compared yet: none of the outcomes that would "
                f"decide it is being recorded. Needs {missing}."
            )

        small = [arm for arm in self.arms if arm.directional]
        best = self.ranked()[0]
        rate = best.rate(metric)
        if rate is None:
            return f"No arm has a measurable {metric} rate yet."

        finding = f"{best.label} leads on {metric} at {rate:.1%} of {best.sent} sent"

        # When *every* arm is too small, the caveat leads. Section 8.8's
        # reasoning is that the most prominent thing on a screen is what gets
        # acted on, and that applies to the first clause of a sentence as
        # much as to the biggest number on a dashboard. "X leads at 100.0%"
        # followed by a hedge is a result somebody will quote without the
        # hedge.
        if len(small) == len(self.arms):
            return (
                f"Too early to call: every arm is under {MIN_SAMPLE_PER_ARM} "
                f"messages. Directionally, {finding}."
            )
        if small:
            return (
                f"{finding}. Directional for {len(small)} of {len(self.arms)} arm(s), "
                f"which are under {MIN_SAMPLE_PER_ARM} messages."
            )
        return f"{finding}."

    def as_dict(self) -> dict[str, Any]:
        return {
            "arms": [arm.as_dict() for arm in self.ranked()],
            "total_sent": self.total_sent,
            "primary_metric": self.primary_metric,
            "measurable": self.measurable,
            "unavailable": {
                outcome: OUTCOME_SOURCES[outcome]
                for outcome, live in self.available.items()
                if not live
            },
            "min_sample_per_arm": MIN_SAMPLE_PER_ARM,
            "summary": self.summarise(),
        }


def results(*, organization: Any, campaign: Any = None) -> ExperimentReport:
    """Group every attempted message by its arm.

    Reads the dimensions off the **message**, not the enrolment, so a report
    run next month describes what was actually sent rather than what the
    enrolment says today.
    """
    available = available_outcomes()

    messages = Message.all_objects.filter(organization=organization, status__in=ATTEMPTED_STATUSES)
    if campaign is not None:
        messages = messages.filter(campaign=campaign)

    rows = messages.values_list("segment__name", "offer__name", "variant__label", "enrollment_id")

    arms: dict[tuple[str, str, str], ArmResult] = {}
    enrollments_by_arm: dict[tuple[str, str, str], set[int]] = {}
    for segment, offer, variant, enrollment_id in rows:
        key = (segment or "", offer or "", variant or "")
        arm = arms.get(key)
        if arm is None:
            arm = ArmResult(segment=key[0], offer=key[1], variant=key[2])
            arms[key] = arm
            enrollments_by_arm[key] = set()
        arm.sent += 1
        enrollments_by_arm[key].add(enrollment_id)

    if available.get("replied"):
        replied = set(
            Enrollment.all_objects.filter(
                organization=organization, status=EnrollmentStatus.REPLIED
            ).values_list("id", flat=True)
        )
        for key, arm in arms.items():
            # Counted per enrolment, not per message: one person replying
            # once is one reply, however many messages reached them.
            arm.replied = len(enrollments_by_arm[key] & replied)

    if available.get("demo"):
        # Per enrolment, like the others: one person booking twice is one
        # person who booked, and counting the second would make an arm look
        # better for a reschedule.
        booked_people = set(
            Meeting.all_objects.filter(
                organization=organization,
                status__in=COUNTED_MEETING_STATUSES,
                person__isnull=False,
            ).values_list("person_id", flat=True)
        )
        if booked_people:
            by_person: dict[int, set[int]] = {}
            for enrollment_id, person_id in Enrollment.all_objects.filter(
                organization=organization,
                pk__in={pk for group in enrollments_by_arm.values() for pk in group},
                person_id__in=booked_people,
            ).values_list("pk", "person_id"):
                by_person.setdefault(person_id, set()).add(enrollment_id)
            booked = {pk for group in by_person.values() for pk in group}
        else:
            booked = set()
        for key, arm in arms.items():
            arm.demo = len(enrollments_by_arm[key] & booked)

    if available.get("paid"):
        paying = attribution.paying_people(organization=organization)
        if paying:
            by_person: dict[int, set[int]] = {}
            for enrollment_id, person_id in Enrollment.all_objects.filter(
                organization=organization,
                pk__in={pk for group in enrollments_by_arm.values() for pk in group},
                person_id__in=paying,
            ).values_list("pk", "person_id"):
                by_person.setdefault(person_id, set()).add(enrollment_id)
            paid = {pk for group in by_person.values() for pk in group}
        else:
            paid = set()
        for key, arm in arms.items():
            arm.paid = len(enrollments_by_arm[key] & paid)

    if available.get("qualified"):
        # The join section 8.10 permitted deferring: capture shipped with
        # 3.3h, attribution ships with the CRM, and this is it.
        #
        # Keyed on `qualified_at` -- whether an opportunity *ever* reached a
        # qualifying stage -- rather than on where its card sits today. An
        # arm's result is a historical claim, and a number that fell because
        # somebody dragged a card this morning would make last quarter's
        # comparison unrepeatable.
        every_enrollment = {pk for group in enrollments_by_arm.values() for pk in group}
        qualified = pipeline_board.qualified_enrollments(
            organization=organization, enrollment_ids=sorted(every_enrollment)
        )
        for key, arm in arms.items():
            arm.qualified = len(enrollments_by_arm[key] & qualified)

    # Sorted here as well as in ``ranked()``, so that ``report.arms`` is
    # itself deterministic -- it is a public attribute and a caller reading it
    # directly should not get a different order on the next run.
    return ExperimentReport(
        arms=sorted(arms.values(), key=lambda arm: arm.label), available=available
    )


__all__ = [
    "MIN_SAMPLE_PER_ARM",
    "OUTCOME_SOURCES",
    "ArmResult",
    "ExperimentReport",
    "available_outcomes",
    "results",
]
