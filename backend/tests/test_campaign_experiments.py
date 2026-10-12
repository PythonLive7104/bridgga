"""Campaign experiments (PRD sections 8.8, 8.9 and 8.10).

Three rules meet here, and what these tests mostly defend is the awkward
place where they disagree.

**Capture cannot be added later.** Which offer a prospect received is
unrecoverable if it was never stored, so the tests check that every attempted
message carries its arm, and that the arm on the message survives the
enrolment being changed afterwards.

**Assignment must be reproducible.** Messages are planned one step at a time
and re-planned by whichever worker gets there first. If assignment were
random, somebody would get variant A of step one and variant B of step two,
the comparison would silently measure a mixture, and every individual row
would look correct. So the tests pin that the same enrolment always lands in
the same arm -- and that it does so across processes, which is why the
implementation cannot use Python's salted ``hash()``.

**A report may not present what it does not know.** Today no outcome has a
source: replies are Phase 3.8, the CRM and revenue are Phase 4. The only
number available is message volume, which is exactly what section 8.8 forbids
as a headline. So the tests assert the report refuses to rank arms, says what
is missing, and never sorts by ``sent`` -- because a leaderboard by volume
rewards the arm that was handed the biggest audience, and somebody would act
on it.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from datetime import time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from apps.campaigns import assignment, experiments, scheduler, services
from apps.campaigns.models import (
    ApprovalMode,
    Campaign,
    Enrollment,
    Message,
    Offer,
    PersonalizeMode,
    Segment,
    Variant,
)
from apps.common.tenancy import tenant_context
from apps.companies import services as company_services
from apps.contacts import services as contact_services
from apps.messaging.models import MailboxConnection, MailboxProvider, MailboxStatus

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def regional_policies() -> None:
    """The nine policies from section 62, seeded for every test here.

    Reference data the product ships with, like the country profiles. Without
    it ``policy_for`` fails closed on every market and no campaign can launch
    -- which is correct behaviour and makes every test in this file about the
    unseeded state instead of the thing it is testing.
    """
    from apps.compliance.policy_seed import seed_policies

    seed_policies()


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


class RecordingProvider:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def verify(self, mailbox: Any) -> None:
        pass

    def send(self, **kwargs: Any) -> str:
        self.sent.append(kwargs)
        return f"<id-{len(self.sent)}@example>"

    @property
    def recipients(self) -> list[str]:
        return [call["to"] for call in self.sent]


@pytest.fixture
def mailbox(organization: Any) -> MailboxConnection:
    with tenant_context(organization=organization):
        connection = MailboxConnection(
            organization=organization,
            provider=MailboxProvider.RESEND,
            email_address="ada@harmattanfleet.example",
            status=MailboxStatus.CONNECTED,
            timezone_name="Africa/Lagos",
            send_window_start=time(0, 0),
            send_window_end=time(23, 59),
            send_days=[0, 1, 2, 3, 4, 5, 6],
            daily_limit=500,
            hourly_limit=500,
        )
        connection.set_secret("re_key")
        connection.save()
        return connection


@pytest.fixture
def make_person(organization: Any) -> Callable[..., Any]:
    def _make(email: str) -> Any:
        with tenant_context(organization=organization):
            company, _ = company_services.upsert_company(
                organization=organization,
                source="test",
                domain=email.split("@", 1)[1],
                name="Acme",
            )
            person, _ = contact_services.upsert_person(
                organization=organization,
                company=company,
                email=email,
                source="test",
                full_name=email.split("@", 1)[0],
            )
            return person

    return _make


@pytest.fixture
def campaign(organization: Any, mailbox: Any) -> Campaign:
    with tenant_context(organization=organization):
        created = Campaign.objects.create(
            organization=organization,
            name="Experiment campaign",
            approval_mode=ApprovalMode.AUTOMATIC,
            # Personalisation off: this suite is about scheduling and arms,
            # and leaving it on would mean every assertion about message text
            # was really an assertion about the AI stub.
            personalize_mode=PersonalizeMode.NONE,
        )
        created.mailboxes.add(mailbox)
        services.add_step(campaign=created, subject="Default subject", body="Default body.")
        return created


@pytest.fixture
def offers(organization: Any) -> list[Offer]:
    with tenant_context(organization=organization):
        return [
            Offer.objects.create(organization=organization, name="Free two-week pilot"),
            Offer.objects.create(organization=organization, name="20% first year"),
        ]


@pytest.fixture
def segment(organization: Any) -> Segment:
    with tenant_context(organization=organization):
        return Segment.objects.create(
            organization=organization,
            name="Kenyan logistics SaaS",
            criteria={"country": "KE", "industry": "logistics software"},
        )


def workday(after: Any = None) -> Any:
    zone = ZoneInfo("Africa/Lagos")
    # Rounded *up* to the next hour, so the moment is always later than real
    # "now" and therefore later than an enrolment created a second ago.
    # Rounding down made this helper time-of-day dependent in exactly the way
    # it exists to prevent: run during working hours it returned a moment
    # already in the past, nothing was due, and six tests failed.
    moment = (after or timezone.now()).astimezone(zone).replace(
        minute=0, second=0, microsecond=0
    ) + timedelta(hours=1)
    while moment.weekday() not in scheduler.RECIPIENT_DAYS or not (
        scheduler.RECIPIENT_HOURS_START <= moment.time() <= scheduler.RECIPIENT_HOURS_END
    ):
        moment += timedelta(hours=1)
    return moment


# --------------------------------------------------------------------------- #
# Assignment is reproducible
# --------------------------------------------------------------------------- #


def test_the_same_enrolment_always_lands_in_the_same_arm(
    campaign: Any, offers: Any, make_person: Any
) -> None:
    person = make_person("one@acme.example")
    with tenant_context(organization=campaign.organization):
        report = services.enroll(campaign=campaign, people=[person], offers=offers)
    enrollment = report.enrolled[0]

    chosen = enrollment.offer
    for _ in range(20):
        assert assignment.assign_offer(enrollment=enrollment, offers=offers) == chosen


def test_assignment_survives_a_new_process(campaign: Any, offers: Any, make_person: Any) -> None:
    """Python's ``hash()`` is salted per process, so code using it would be
    stable in a test, stable in one worker, and inconsistent across the four
    actually running. This asserts the implementation is not doing that."""
    person = make_person("two@acme.example")
    with tenant_context(organization=campaign.organization):
        enrollment = services.enroll(campaign=campaign, people=[person], offers=offers).enrolled[0]

    key = str(enrollment.public_id)
    here = assignment.arm_index(key=key, dimension="offer", count=2)

    # A genuinely separate interpreter, with its own hash seed.
    result = subprocess.run(  # noqa: S603 -- our own interpreter, our own literal
        [
            sys.executable,
            "-c",
            "import hashlib,sys;"
            'd=hashlib.sha256((sys.argv[1]+"|offer").encode()).digest();'
            'print(int.from_bytes(d[:8],"big")%2)',
            key,
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    assert int(result.stdout.strip()) == here


def test_re_planning_cannot_move_somebody_between_variants(campaign: Any, make_person: Any) -> None:
    """The bug this prevents is invisible per row: step one from arm A and
    step two from arm B, with every message looking correct on its own."""
    step = campaign.steps.first()
    with tenant_context(organization=campaign.organization):
        services.add_variant(step=step, label="A", subject="A subject", body="A body.")
        services.add_variant(step=step, label="B", subject="B subject", body="B body.")
        enrollment = services.enroll(
            campaign=campaign, people=[make_person("three@acme.example")]
        ).enrolled[0]

    first = scheduler.plan_next(enrollment)
    chosen = first.variant

    for _ in range(10):
        assert scheduler.plan_next(enrollment).variant == chosen


def test_the_arms_are_independent_of_each_other(campaign: Any) -> None:
    """Without a per-dimension key, everybody in offer arm 0 would also be in
    variant arm 0, and neither experiment could be read on its own."""
    pairs = {
        (
            assignment.arm_index(key=f"id-{i}", dimension="offer", count=2),
            assignment.arm_index(key=f"id-{i}", dimension="variant:1", count=2),
        )
        for i in range(60)
    }

    assert len(pairs) == 4, "all four combinations of two two-arm splits should occur"


def test_the_split_is_roughly_even(campaign: Any) -> None:
    counts = [0, 0]
    for i in range(400):
        counts[assignment.arm_index(key=f"person-{i}", dimension="offer", count=2)] += 1

    assert min(counts) > 150, f"lopsided split: {counts}"


def test_a_single_option_needs_no_hashing(campaign: Any, make_person: Any) -> None:
    person = make_person("four@acme.example")
    with tenant_context(organization=campaign.organization):
        only = Offer.objects.create(organization=campaign.organization, name="The only offer")
        enrollment = services.enroll(campaign=campaign, people=[person], offers=[only]).enrolled[0]

    assert enrollment.offer_id == only.pk


def test_no_offers_means_no_offer_not_a_crash(campaign: Any, make_person: Any) -> None:
    with tenant_context(organization=campaign.organization):
        enrollment = services.enroll(
            campaign=campaign, people=[make_person("five@acme.example")]
        ).enrolled[0]

    assert enrollment.offer is None
    assert scheduler.plan_next(enrollment).offer is None


# --------------------------------------------------------------------------- #
# Capture
# --------------------------------------------------------------------------- #


def test_every_message_records_its_arm(
    campaign: Any, segment: Any, offers: Any, make_person: Any
) -> None:
    step = campaign.steps.first()
    with tenant_context(organization=campaign.organization):
        services.add_variant(step=step, label="A", subject="A subject", body="A body.")
        services.add_variant(step=step, label="B", subject="B subject", body="B body.")
        services.enroll(
            campaign=campaign,
            people=[make_person(f"p{i}@acme.example") for i in range(6)],
            segment=segment,
            offers=offers,
        )
    when = workday()
    services.launch(campaign=campaign, now=when)

    for message in Message.all_objects.filter(campaign=campaign):
        assert message.segment_id == segment.pk
        assert message.offer_id is not None
        assert message.variant_id is not None


def test_the_variants_copy_is_what_gets_sent(campaign: Any, make_person: Any) -> None:
    """A step with variants ignores its own text. Falling back per field would
    let a half-filled variant mix two pieces of copy."""
    step = campaign.steps.first()
    with tenant_context(organization=campaign.organization):
        services.add_variant(step=step, label="A", subject="A subject", body="A body.")
        services.add_variant(step=step, label="B", subject="B subject", body="B body.")
        enrollment = services.enroll(
            campaign=campaign, people=[make_person("six@acme.example")]
        ).enrolled[0]
    when = workday()
    services.launch(campaign=campaign, now=when)

    message = Message.all_objects.get(enrollment=enrollment)
    provider = RecordingProvider()
    scheduler.send_one(message, now=when, provider=provider)

    assert message.variant is not None
    assert provider.sent[0]["subject"] == message.variant.subject
    assert message.variant.body in provider.sent[0]["text"]
    assert "Default body." not in provider.sent[0]["text"]


def test_the_arm_on_the_message_survives_the_enrolment_changing(
    campaign: Any, offers: Any, make_person: Any
) -> None:
    """What was sent must keep saying what it was, not what the enrolment
    says today. Same reasoning as the stored body and address."""
    with tenant_context(organization=campaign.organization):
        enrollment = services.enroll(
            campaign=campaign, people=[make_person("seven@acme.example")], offers=offers
        ).enrolled[0]
    when = workday()
    services.launch(campaign=campaign, now=when)
    message = Message.all_objects.get(enrollment=enrollment)
    original = message.offer_id

    other = next(offer for offer in offers if offer.pk != original)
    enrollment.offer = other
    enrollment.save(update_fields=["offer"])

    message.refresh_from_db()
    assert message.offer_id == original


def test_a_step_with_no_variants_still_works(campaign: Any, make_person: Any) -> None:
    """Variants are opt-in; every campaign built before them keeps working."""
    with tenant_context(organization=campaign.organization):
        enrollment = services.enroll(
            campaign=campaign, people=[make_person("eight@acme.example")]
        ).enrolled[0]

    message = scheduler.plan_next(enrollment)

    assert message.variant is None
    assert message.subject == "Default subject"


def test_a_variant_cannot_be_added_once_messages_exist(campaign: Any, make_person: Any) -> None:
    """A third arm added halfway through would be exposed to a different week,
    a different warmup state and a different audience remainder."""
    step = campaign.steps.first()
    with tenant_context(organization=campaign.organization):
        enrollment = services.enroll(
            campaign=campaign, people=[make_person("nine@acme.example")]
        ).enrolled[0]
    scheduler.plan_next(enrollment)

    with tenant_context(organization=campaign.organization):
        with pytest.raises(services.CampaignError) as exc:
            services.add_variant(step=step, label="C", subject="Late", body="Late.")

    assert "already been written" in str(exc.value)


def test_a_dimension_with_messages_cannot_be_deleted(
    campaign: Any, segment: Any, make_person: Any
) -> None:
    """Deleting the label would leave the messages there but unattributable --
    a silent loss, which is the one thing section 8.10 exists to prevent."""
    from django.db.models import ProtectedError

    with tenant_context(organization=campaign.organization):
        services.enroll(
            campaign=campaign, people=[make_person("ten@acme.example")], segment=segment
        )
    when = workday()
    services.launch(campaign=campaign, now=when)

    with pytest.raises(ProtectedError) as exc:
        segment.delete()

    assert "unattributable" in str(exc.value)


def test_an_inactive_variant_is_not_assigned_but_keeps_its_messages(
    campaign: Any, make_person: Any
) -> None:
    step = campaign.steps.first()
    with tenant_context(organization=campaign.organization):
        kept = services.add_variant(step=step, label="A", subject="A", body="A body.")
        services.add_variant(step=step, label="B", subject="B", body="B body.")
        kept.is_active = False
        kept.save(update_fields=["is_active"])
        enrollments = services.enroll(
            campaign=campaign,
            people=[make_person(f"q{i}@acme.example") for i in range(6)],
        ).enrolled

    for enrollment in enrollments:
        assert scheduler.plan_next(enrollment).variant.label == "B"


# --------------------------------------------------------------------------- #
# The report, and what it refuses to say
# --------------------------------------------------------------------------- #


def test_no_outcome_source_means_no_winner(
    organization: Any, campaign: Any, segment: Any, offers: Any, make_person: Any
) -> None:
    """The heart of this module. Replies are Phase 3.8, the CRM and revenue
    Phase 4, so the only number available is volume -- which section 8.8
    forbids as a headline. The report has to say so rather than rank."""
    with tenant_context(organization=organization):
        services.enroll(
            campaign=campaign,
            people=[make_person(f"r{i}@acme.example") for i in range(6)],
            segment=segment,
            offers=offers,
        )
    when = workday()
    services.launch(campaign=campaign, now=when)
    scheduler.run_due(now=when, provider=RecordingProvider())

    report = experiments.results(organization=organization)

    assert report.total_sent == 6
    assert report.primary_metric == "", "nothing is measurable yet"
    assert "No arm can be compared yet" in report.summarise()
    # Names the roadmap item rather than leaving "unavailable" ambiguous.
    assert "Phase 4" in report.summarise()
    for arm in report.arms:
        assert arm.qualified is None, "unavailable is not zero"
        assert arm.paid is None
        assert arm.rate("paid") is None


def test_arms_are_never_ranked_by_volume(
    organization: Any, campaign: Any, offers: Any, make_person: Any
) -> None:
    """A leaderboard by ``sent`` rewards the arm given the biggest audience,
    and somebody would act on it."""
    with tenant_context(organization=organization):
        # Lopsided on purpose. "20% first year" goes to one person and "Free
        # two-week pilot" to eight, so alphabetical order and volume order
        # disagree -- which is the only way to tell a neutral ordering from a
        # leaderboard.
        services.enroll(
            campaign=campaign, people=[make_person("solo@acme.example")], offers=[offers[1]]
        )
        services.enroll(
            campaign=campaign,
            people=[make_person(f"s{i}@acme.example") for i in range(8)],
            offers=[offers[0]],
        )
    when = workday()
    services.launch(campaign=campaign, now=when)
    scheduler.run_due(now=when, provider=RecordingProvider())

    report = experiments.results(organization=organization)
    ordered = report.ranked()

    assert report.primary_metric == "", "this test is about the no-metric case"
    assert len(ordered) == 2
    # Stably arbitrary, and visibly unrelated to performance.
    assert [arm.label for arm in ordered] == sorted(arm.label for arm in ordered)
    assert ordered[0].sent == 1, (
        "the eight-message arm came first, so the report ranked by volume -- section 8.8 forbids it"
    )


def test_arm_order_does_not_depend_on_the_database(
    organization: Any, campaign: Any, offers: Any, make_person: Any
) -> None:
    """Two runs must agree. The first version took whatever order the rows
    arrived in, so a caller could not tell arbitrary from meaningful."""
    with tenant_context(organization=organization):
        services.enroll(
            campaign=campaign,
            people=[make_person(f"y{i}@acme.example") for i in range(6)],
            offers=offers,
        )
    when = workday()
    services.launch(campaign=campaign, now=when)
    scheduler.run_due(now=when, provider=RecordingProvider())

    runs = {
        tuple(arm.label for arm in experiments.results(organization=organization).arms)
        for _ in range(5)
    }

    assert len(runs) == 1


def test_a_small_arm_is_labelled_directional(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    """Computed from the sample, never chosen by whoever is reporting."""
    with tenant_context(organization=organization):
        services.enroll(
            campaign=campaign, people=[make_person(f"t{i}@acme.example") for i in range(3)]
        )
    when = workday()
    services.launch(campaign=campaign, now=when)
    scheduler.run_due(now=when, provider=RecordingProvider())

    report = experiments.results(organization=organization)

    assert report.arms[0].sent == 3
    assert report.arms[0].directional is True
    assert experiments.MIN_SAMPLE_PER_ARM > 3


def test_a_reply_lights_up_the_reply_metric(
    organization: Any, campaign: Any, offers: Any, make_person: Any
) -> None:
    """Once a reply exists the metric becomes real, and the report starts
    answering. Nothing else in the module changes."""
    with tenant_context(organization=organization):
        services.enroll(
            campaign=campaign,
            people=[make_person(f"u{i}@acme.example") for i in range(6)],
            offers=offers,
        )
    when = workday()
    services.launch(campaign=campaign, now=when)
    scheduler.run_due(now=when, provider=RecordingProvider())

    assert experiments.results(organization=organization).primary_metric == ""

    enrollment = Enrollment.all_objects.filter(campaign=campaign).first()
    services.record_reply(enrollment=enrollment)

    report = experiments.results(organization=organization)
    assert report.primary_metric == "replied"
    assert sum(arm.replied or 0 for arm in report.arms) == 1
    # The caveat leads, because every arm is still tiny. "X leads at 100%"
    # followed by a hedge is a result somebody quotes without the hedge.
    assert report.summarise().startswith("Too early to call")
    assert "Directionally" in report.summarise()
    assert "leads on replied" in report.summarise()


def test_a_finding_leads_only_once_an_arm_is_big_enough(organization: Any) -> None:
    """Built directly rather than by sending 60 messages: this is about the
    sentence, and the sentence is what somebody will copy into a slide."""
    big = experiments.ArmResult(segment="s", offer="winner", variant="", sent=200, replied=20)
    other = experiments.ArmResult(segment="s", offer="loser", variant="", sent=200, replied=4)
    report = experiments.ExperimentReport(
        arms=[big, other],
        available={"replied": True, "qualified": False, "demo": False, "paid": False},
    )

    summary = report.summarise()

    assert not summary.startswith("Too early to call")
    assert summary.startswith("s / winner leads on replied at 10.0%")
    assert "Directional" not in summary, "both arms are over the floor"


def test_one_big_arm_and_one_small_one_still_flags_the_small(organization: Any) -> None:
    report = experiments.ExperimentReport(
        arms=[
            experiments.ArmResult(segment="s", offer="big", variant="", sent=200, replied=20),
            experiments.ArmResult(segment="s", offer="tiny", variant="", sent=4, replied=2),
        ],
        available={"replied": True, "qualified": False, "demo": False, "paid": False},
    )

    summary = report.summarise()

    # The tiny arm's 50% beats the big arm's 10%, so it leads -- but the
    # sentence says which part of that is not to be trusted.
    assert "Directional for 1 of 2 arm(s)" in summary


def test_a_reply_counts_once_however_many_messages_reached_them(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    with tenant_context(organization=organization):
        services.add_step(campaign=campaign, subject="Follow up", body="Again.", delay_days=3)
        enrollment = services.enroll(
            campaign=campaign, people=[make_person("twice@acme.example")]
        ).enrolled[0]
    when = workday()
    services.launch(campaign=campaign, now=when)
    first = Message.all_objects.get(enrollment=enrollment)
    scheduler.send_one(first, now=when, provider=RecordingProvider())
    enrollment.refresh_from_db()
    second = scheduler.plan_next(enrollment, now=when)
    scheduler.send_one(second, now=second.scheduled_for, provider=RecordingProvider())
    enrollment.refresh_from_db()
    services.record_reply(enrollment=enrollment)

    report = experiments.results(organization=organization)

    assert report.arms[0].sent == 2
    assert report.arms[0].replied == 1


def test_an_empty_rate_is_undefined_not_zero(organization: Any) -> None:
    """Zero out of zero rendered as 0.0% invites comparison with arms that
    actually ran."""
    arm = experiments.ArmResult(segment="s", offer="o", variant="v", sent=0, replied=0)

    assert arm.rate("replied") is None


def test_an_organization_sees_only_its_own_arms(
    organization: Any, other_organization: Any, campaign: Any, make_person: Any
) -> None:
    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("v0@acme.example")])
    when = workday()
    services.launch(campaign=campaign, now=when)
    scheduler.run_due(now=when, provider=RecordingProvider())

    assert experiments.results(organization=organization).total_sent == 1
    assert experiments.results(organization=other_organization).total_sent == 0


def test_blocked_messages_are_not_counted_as_sent(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    """They never reached the network, so they are not exposure."""
    from apps.compliance import services as compliance

    person = make_person("blocked@acme.example")
    with tenant_context(organization=organization):
        enrollment = services.enroll(campaign=campaign, people=[person]).enrolled[0]
    when = workday()
    services.launch(campaign=campaign, now=when)
    with tenant_context(organization=organization):
        compliance.suppress(
            organization=organization, address=person.email, reason="unsubscribed", source="t"
        )
    scheduler.send_one(
        Message.all_objects.get(enrollment=enrollment), now=when, provider=RecordingProvider()
    )

    assert experiments.results(organization=organization).total_sent == 0


def test_the_report_is_empty_before_anything_is_sent(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("w0@acme.example")])
    services.launch(campaign=campaign, now=workday())

    report = experiments.results(organization=organization)

    assert report.arms == []
    assert "No messages have been sent" in report.summarise()


def test_the_report_serialises_with_what_is_missing_named(
    organization: Any, campaign: Any, segment: Any, make_person: Any
) -> None:
    """A client rendering this must be able to show "not measured yet" and
    why, without hardcoding the roadmap."""
    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("x0@acme.example")], segment=segment)
    when = workday()
    services.launch(campaign=campaign, now=when)
    scheduler.run_due(now=when, provider=RecordingProvider())

    payload = experiments.results(organization=organization).as_dict()

    assert payload["primary_metric"] == ""
    assert payload["measurable"] == []
    assert set(payload["unavailable"]) == set(experiments.OUTCOME_SOURCES)
    assert payload["arms"][0]["outcomes"]["paid"]["count"] is None
    assert payload["min_sample_per_arm"] == experiments.MIN_SAMPLE_PER_ARM


def test_every_outcome_names_a_source(organization: Any) -> None:
    """``available_outcomes`` and ``OUTCOME_SOURCES`` must not drift: an
    outcome with no named source would render as "unavailable" with no
    explanation, which is the ambiguity section 8.9 forbids."""
    assert set(experiments.available_outcomes()) == set(experiments.OUTCOME_SOURCES)
    for outcome, source in experiments.OUTCOME_SOURCES.items():
        assert source.strip(), outcome


def test_a_segment_keeps_how_it_was_defined(segment: Any) -> None:
    """Descriptive, never re-run. An arm whose membership changes after the
    fact cannot be compared with anything."""
    assert segment.criteria == {"country": "KE", "industry": "logistics software"}


def test_variants_are_scoped_to_their_step(campaign: Any) -> None:
    step = campaign.steps.first()
    with tenant_context(organization=campaign.organization):
        second = services.add_step(campaign=campaign, subject="Two", body="Two.")
        services.add_variant(step=step, label="A", subject="A", body="A.")
        services.add_variant(step=second, label="A", subject="A2", body="A2.")

        assert Variant.objects.filter(step=step).count() == 1
        assert Variant.objects.filter(step=second).count() == 1
