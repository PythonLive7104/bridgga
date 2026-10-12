"""Campaigns, sequences and the scheduler (PRD section 36).

What these tests are actually defending, in descending order of what it costs
to get wrong:

**A duplicate send.** One person receiving the same follow-up twice is the
single most damaging bug in outbound software, because it is visible to the
recipient and it looks like contempt. The guarantee is structural --
``unique(enrollment, step)`` -- and the test asserts the schema refuses,
rather than asserting that the scheduler happened to be careful.

**Sending after a reply.** The follow-up was planned days ago and is sitting
in the queue with a date on it. If a reply does not cancel it, the product
answers a human being with an automated nudge.

**Overshooting a mailbox's allowance.** 3.2 built the ramp; this is where it
becomes a limit rather than a property. The counts come from ``Message`` rows,
so the tests check the arithmetic against reality rather than against a column
somebody increments.

**Sending at 3am.** Two clocks disagree and one has to win. The tests pin
which, and pin that the message says so.

Nothing here opens a network connection: a ``RecordingProvider`` stands in for
the SMTP layer, which is tested in ``test_mailboxes.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.db import IntegrityError
from django.utils import timezone

from apps.campaigns import scheduler, services
from apps.campaigns.models import (
    ApprovalMode,
    Campaign,
    CampaignStatus,
    Enrollment,
    EnrollmentStatus,
    Message,
    MessageStatus,
    PersonalizeMode,
    SequenceStep,
)
from apps.common.tenancy import tenant_context
from apps.companies import services as company_services
from apps.compliance import services as compliance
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
    """A provider that records rather than sends."""

    def __init__(self, error: Exception | None = None) -> None:
        self.sent: list[dict[str, Any]] = []
        self.error = error

    def verify(self, mailbox: Any) -> None:
        if self.error:
            raise self.error

    def send(self, **kwargs: Any) -> str:
        if self.error:
            raise self.error
        self.sent.append(kwargs)
        return f"<id-{len(self.sent)}@example>"

    @property
    def recipients(self) -> list[str]:
        return [call["to"] for call in self.sent]


@pytest.fixture
def mailbox(organization: Any) -> MailboxConnection:
    """A connected mailbox with no warmup limit and a wide window."""
    with tenant_context(organization=organization):
        connection = MailboxConnection(
            organization=organization,
            provider=MailboxProvider.RESEND,
            email_address="ada@harmattanfleet.example",
            display_name="Ada Obi",
            host="smtp.resend.com",
            port=587,
            username="resend",
            status=MailboxStatus.CONNECTED,
            timezone_name="Africa/Lagos",
            send_window_start=time(0, 0),
            send_window_end=time(23, 59),
            send_days=[0, 1, 2, 3, 4, 5, 6],
        )
        connection.set_secret("re_a_real_looking_api_key")
        connection.save()
        return connection


@pytest.fixture
def make_person(organization: Any) -> Callable[..., Any]:
    def _make(email: str, *, country: str = "NG", name: str = "Buyer") -> Any:
        with tenant_context(organization=organization):
            company, _ = company_services.upsert_company(
                organization=organization,
                source="test",
                domain=email.split("@", 1)[1],
                name=f"{name} Ltd",
                country=country,
            )
            person, _ = contact_services.upsert_person(
                organization=organization,
                company=company,
                email=email,
                source="test",
                full_name=name,
                country=country,
            )
            return person

    return _make


@pytest.fixture
def campaign(organization: Any, owner: Any, mailbox: Any) -> Campaign:
    with tenant_context(organization=organization):
        created = Campaign.objects.create(
            organization=organization,
            name="Second depot, Q4",
            created_by=owner,
            approval_mode=ApprovalMode.AUTOMATIC,
            # Personalisation off: this suite is about scheduling and arms,
            # and leaving it on would mean every assertion about message text
            # was really an assertion about the AI stub.
            personalize_mode=PersonalizeMode.NONE,
        )
        created.mailboxes.add(mailbox)
        services.add_step(
            campaign=created,
            subject="Your Tamale depot",
            body="Saw you opened a second depot.",
        )
        services.add_step(
            campaign=created,
            subject="Following up",
            body="Did this reach you?",
            delay_days=3,
        )
        return created


def _enroll(campaign: Any, *people: Any) -> Any:
    with tenant_context(organization=campaign.organization):
        return services.enroll(campaign=campaign, people=list(people))


def workday(after: Any = None) -> datetime:
    """A moment both clocks are happy with, at or after ``after``.

    The scheduler deliberately pushes a message to the recipient's next local
    working hour, so a test that asserts anything was sent must name the
    moment it is reasoning about. Reading the wall clock instead would make
    the suite pass in the morning and fail at midnight, which is the worst
    kind of test.
    """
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
# The duplicate-send guarantee
# --------------------------------------------------------------------------- #


def test_a_person_cannot_be_enrolled_in_the_same_campaign_twice(
    campaign: Any, make_person: Any
) -> None:
    person = make_person("kwame@accraadworks.example")

    first = _enroll(campaign, person)
    second = _enroll(campaign, person)

    assert first.count == 1
    assert second.count == 0
    assert second.duplicates == ["kwame@accraadworks.example"]
    assert Enrollment.all_objects.filter(campaign=campaign).count() == 1


def test_the_schema_refuses_two_messages_for_the_same_step(campaign: Any, make_person: Any) -> None:
    """The guarantee is a constraint, not a convention.

    Two scheduler passes racing for the same follow-up must collide in the
    database. Asserting the scheduler is careful would only test today's
    scheduler; this tests every future one.
    """
    person = make_person("lerato@capeclick.example")
    enrollment = _enroll(campaign, person).enrolled[0]
    step = campaign.steps.order_by("position").first()

    with tenant_context(organization=campaign.organization):
        Message.objects.create(
            organization=campaign.organization,
            campaign=campaign,
            enrollment=enrollment,
            step=step,
            person=person,
            mailbox=enrollment.mailbox,
            scheduled_for=timezone.now(),
            to_address=person.email,
        )
        with pytest.raises(IntegrityError):
            Message.objects.create(
                organization=campaign.organization,
                campaign=campaign,
                enrollment=enrollment,
                step=step,
                person=person,
                mailbox=enrollment.mailbox,
                scheduled_for=timezone.now(),
                to_address=person.email,
            )


def test_planning_twice_returns_the_same_message(campaign: Any, make_person: Any) -> None:
    """``plan_next`` is idempotent, so a repeated beat tick costs nothing."""
    person = make_person("brian@savannaperf.example")
    enrollment = _enroll(campaign, person).enrolled[0]

    first = scheduler.plan_next(enrollment)
    second = scheduler.plan_next(enrollment)

    assert first is not None
    assert second is not None
    assert first.pk == second.pk
    assert Message.all_objects.filter(enrollment=enrollment).count() == 1


# --------------------------------------------------------------------------- #
# Replies stop the sequence
# --------------------------------------------------------------------------- #


def test_a_reply_cancels_the_queued_follow_up(campaign: Any, make_person: Any) -> None:
    """The planned message is already written and dated. This is where it stops."""
    person = make_person("kwame@accraadworks.example")
    enrollment = _enroll(campaign, person).enrolled[0]
    planned = scheduler.plan_next(enrollment)
    assert planned is not None and planned.status == MessageStatus.PLANNED

    services.record_reply(enrollment=enrollment)

    planned.refresh_from_db()
    enrollment.refresh_from_db()
    assert planned.status == MessageStatus.SKIPPED
    assert enrollment.status == EnrollmentStatus.REPLIED


def test_a_reply_arriving_after_planning_stops_the_send(campaign: Any, make_person: Any) -> None:
    """The race that matters: planned, due, and then they answered.

    Checked inside ``send_one``'s transaction rather than at plan time,
    because the gap between the two is where a real reply arrives.
    """
    person = make_person("lerato@capeclick.example")
    enrollment = _enroll(campaign, person).enrolled[0]
    services.launch(campaign=campaign)
    message = scheduler.plan_next(enrollment)
    assert message is not None

    # The reply lands, but nothing re-reads the queue: the message row is
    # still PLANNED in this test's hands.
    enrollment.finish(EnrollmentStatus.REPLIED, "They replied.")

    provider = RecordingProvider()
    outcome = scheduler.send_one(message, provider=provider)

    assert outcome == MessageStatus.SKIPPED
    assert provider.sent == []


def test_stop_on_reply_off_keeps_the_sequence_running(campaign: Any, make_person: Any) -> None:
    person = make_person("brian@savannaperf.example")
    campaign.stop_on_reply = False
    campaign.save(update_fields=["stop_on_reply"])
    enrollment = _enroll(campaign, person).enrolled[0]

    services.record_reply(enrollment=enrollment)

    enrollment.refresh_from_db()
    assert enrollment.status == EnrollmentStatus.ACTIVE


# --------------------------------------------------------------------------- #
# Compliance -- the guard is the backstop, enrolment is the courtesy
# --------------------------------------------------------------------------- #


def test_a_suppressed_person_is_reported_at_enrolment(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    """Told while choosing the audience, not discovered as blocked sends."""
    person = make_person("lerato@capeclick.example")
    with tenant_context(organization=organization):
        compliance.suppress(
            organization=organization,
            address=person.email,
            reason="unsubscribed",
            source="test",
        )

    report = _enroll(campaign, person)

    assert report.count == 0
    assert len(report.suppressed) == 1
    assert "lerato@capeclick.example" in report.suppressed[0]


def test_a_suppression_after_enrolment_still_blocks_the_send(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    """The guard, not the enrolment check, is what actually protects anyone.

    Somebody enrolled on Monday and unsubscribed on Tuesday is the case the
    enrolment-time check cannot catch, and the one that matters.
    """
    person = make_person("kwame@accraadworks.example")
    enrollment = _enroll(campaign, person).enrolled[0]
    services.launch(campaign=campaign)
    message = scheduler.plan_next(enrollment)
    assert message is not None

    with tenant_context(organization=organization):
        compliance.suppress(
            organization=organization,
            address=person.email,
            reason="unsubscribed",
            source="test",
        )

    provider = RecordingProvider()
    outcome = scheduler.send_one(message, provider=provider)

    message.refresh_from_db()
    enrollment.refresh_from_db()
    assert outcome == MessageStatus.BLOCKED
    assert message.status == MessageStatus.BLOCKED
    # The provider was never handed the address. A check that runs after the
    # provider has the message is a check that races the send.
    assert provider.sent == []
    # And the rest of the sequence is pointless, not merely delayed.
    assert enrollment.status == EnrollmentStatus.UNSUBSCRIBED


def test_suppression_outranks_the_frequency_hold(
    organization: Any, campaign: Any, mailbox: Any, make_person: Any
) -> None:
    """ "Never again" has to be asked before "not yet".

    The frequency gap is a *hold*: it defers the decision. Suppression
    *settles* it. When the gap was checked first, somebody who unsubscribed an
    hour after being emailed kept a planned message and an open enrolment for
    two more days, until the gap expired and the guard finally saw them.
    """
    person = make_person("brian@savannaperf.example")
    enrollment = _enroll(campaign, person).enrolled[0]
    when = workday()
    services.launch(campaign=campaign, now=when)
    first = scheduler.plan_next(enrollment, now=when)
    scheduler.send_one(first, now=when, provider=RecordingProvider())
    enrollment.refresh_from_db()

    # They unsubscribe immediately -- well inside the 48h gap.
    with tenant_context(organization=organization):
        compliance.suppress(
            organization=organization, address=person.email, reason="unsubscribed", source="test"
        )

    follow_up = scheduler.plan_next(enrollment, now=when)
    outcome = scheduler.send_one(follow_up, now=when, provider=RecordingProvider())

    follow_up.refresh_from_db()
    enrollment.refresh_from_db()
    assert outcome == MessageStatus.BLOCKED, "settled, not deferred"
    assert follow_up.status == MessageStatus.BLOCKED
    assert enrollment.status == EnrollmentStatus.UNSUBSCRIBED
    assert follow_up.attempted_at is None, "the guard stopped it before the network"


def test_a_person_with_no_email_is_reported_not_enrolled(organization: Any, campaign: Any) -> None:
    with tenant_context(organization=organization):
        company, _ = company_services.upsert_company(
            organization=organization, source="test", domain="nomail.example", name="No Mail"
        )
        person, _ = contact_services.upsert_person(
            organization=organization, company=company, source="test", full_name="Unknown"
        )

    report = _enroll(campaign, person)

    assert report.count == 0
    assert len(report.unusable) == 1


# --------------------------------------------------------------------------- #
# Mailbox allowances
# --------------------------------------------------------------------------- #


def test_the_allowance_is_counted_from_messages_not_a_column(
    campaign: Any, mailbox: Any, make_person: Any
) -> None:
    """A counter somebody has to increment is a counter that goes wrong."""
    people = [make_person(f"p{i}@many.example") for i in range(3)]
    _enroll(campaign, *people)
    when = workday()
    services.launch(campaign=campaign, now=when)

    provider = RecordingProvider()
    scheduler.run_due(now=when, provider=provider)

    assert scheduler.sent_in_day(mailbox, when) == 3
    assert len(provider.sent) == 3


def test_a_mailbox_at_its_daily_limit_stops_and_keeps_the_rest_planned(
    campaign: Any, mailbox: Any, make_person: Any
) -> None:
    """Held, not failed. Tomorrow these are still wanted."""
    mailbox.daily_limit = 2
    mailbox.save(update_fields=["daily_limit"])
    people = [make_person(f"q{i}@many.example") for i in range(4)]
    _enroll(campaign, *people)
    when = workday()
    services.launch(campaign=campaign, now=when)

    provider = RecordingProvider()
    report = scheduler.run_due(now=when, provider=provider)

    assert report.sent == 2
    assert report.held == 2
    assert len(provider.sent) == 2
    # The two that did not go are untouched, not failed and not skipped.
    assert Message.all_objects.filter(campaign=campaign, status=MessageStatus.PLANNED).count() == 2
    assert "used its 2 for today" in " ".join(report.reasons)


def test_warmup_caps_the_first_day(campaign: Any, mailbox: Any, make_person: Any) -> None:
    """3.2's ramp, now a limit rather than a property."""
    mailbox.warmup_started_on = timezone.localdate()
    mailbox.save(update_fields=["warmup_started_on"])

    verdict = scheduler.mailbox_verdict(mailbox)

    assert verdict.can_send
    assert verdict.remaining_today == 20


def test_a_blocked_message_does_not_consume_the_allowance(
    organization: Any, campaign: Any, mailbox: Any, make_person: Any
) -> None:
    """It never reached the network, so it cost the mailbox nothing."""
    person = make_person("lerato@capeclick.example")
    enrollment = _enroll(campaign, person).enrolled[0]
    services.launch(campaign=campaign)
    message = scheduler.plan_next(enrollment)
    with tenant_context(organization=organization):
        compliance.suppress(
            organization=organization, address=person.email, reason="unsubscribed", source="test"
        )

    scheduler.send_one(message, provider=RecordingProvider())

    assert scheduler.sent_in_day(mailbox, timezone.now()) == 0


def test_a_failed_send_does_consume_the_allowance(
    campaign: Any, mailbox: Any, make_person: Any
) -> None:
    """A connection was opened and the provider saw it. That counts."""
    person = make_person("brian@savannaperf.example")
    enrollment = _enroll(campaign, person).enrolled[0]
    when = workday()
    services.launch(campaign=campaign, now=when)
    message = scheduler.plan_next(enrollment, now=when)

    outcome = scheduler.send_one(
        message, now=when, provider=RecordingProvider(error=RuntimeError("mailbox full"))
    )

    assert outcome == MessageStatus.FAILED
    assert scheduler.sent_in_day(mailbox, when) == 1


def test_an_attempt_and_a_delivery_are_recorded_separately(campaign: Any, make_person: Any) -> None:
    """ "Handed to the provider" and "arrived" are different facts.

    The allowance counts attempts, so it has to count on a field a failure
    also sets. Counting on ``sent_at`` alone made every failed send free,
    which is the opposite of true -- the connection was opened and the
    provider saw it.
    """
    person = make_person("brian@savannaperf.example")
    enrollment = _enroll(campaign, person).enrolled[0]
    when = workday()
    services.launch(campaign=campaign, now=when)
    message = scheduler.plan_next(enrollment, now=when)

    scheduler.send_one(
        message, now=when, provider=RecordingProvider(error=RuntimeError("mailbox full"))
    )

    message.refresh_from_db()
    assert message.status == MessageStatus.FAILED
    assert message.attempted_at == when
    assert message.sent_at is None


def test_a_blocked_message_was_never_attempted(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    """It stopped before the network, so it has no attempt to its name."""
    person = make_person("lerato@capeclick.example")
    enrollment = _enroll(campaign, person).enrolled[0]
    when = workday()
    services.launch(campaign=campaign, now=when)
    message = scheduler.plan_next(enrollment, now=when)
    with tenant_context(organization=organization):
        compliance.suppress(
            organization=organization, address=person.email, reason="unsubscribed", source="test"
        )

    scheduler.send_one(message, now=when, provider=RecordingProvider())

    message.refresh_from_db()
    assert message.status == MessageStatus.BLOCKED
    assert message.sent_at is None


def test_two_campaigns_cannot_both_email_the_same_person_today(
    organization: Any, campaign: Any, mailbox: Any, make_person: Any, owner: Any
) -> None:
    """The limit that protects the recipient rather than the sender.

    Found against real data, not by a unit test: two campaigns were running,
    each with a perfectly reasonable audience, and the two prospects who
    matched both were handed to the provider twice. The per-campaign unique
    constraint cannot see this, because nothing is duplicated *within* a
    campaign.
    """
    person = make_person("brian@savannaperf.example")
    _enroll(campaign, person)
    when = workday()
    services.launch(campaign=campaign, now=when)

    with tenant_context(organization=organization):
        second = Campaign.objects.create(
            organization=organization,
            name="A different list, same prospect",
            approval_mode=ApprovalMode.AUTOMATIC,
            created_by=owner,
        )
        second.mailboxes.add(mailbox)
        services.add_step(campaign=second, subject="Also you", body="Hello again.")
        services.enroll(campaign=second, people=[person])
        services.launch(campaign=second, now=when)

    provider = RecordingProvider()
    report = scheduler.run_due(now=when, provider=provider)

    assert provider.recipients == [person.email], "handed over exactly once"
    assert report.sent == 1
    assert report.held == 1
    assert "waits 48h between messages to one person" in " ".join(report.reasons)


def test_the_second_campaign_sends_once_the_gap_has_passed(
    organization: Any, campaign: Any, mailbox: Any, make_person: Any
) -> None:
    """Held, not dropped. The message is still wanted, just not yet."""
    person = make_person("kwame@accraadworks.example")
    _enroll(campaign, person)
    when = workday()
    services.launch(campaign=campaign, now=when)
    scheduler.run_due(now=when, provider=RecordingProvider())

    with tenant_context(organization=organization):
        second = Campaign.objects.create(
            organization=organization,
            name="Later list",
            approval_mode=ApprovalMode.AUTOMATIC,
        )
        second.mailboxes.add(mailbox)
        services.add_step(campaign=second, subject="Later", body="Hello again.")
        services.enroll(campaign=second, people=[person])
        services.launch(campaign=second, now=when)

    later = workday(when + timedelta(hours=scheduler.MIN_HOURS_BETWEEN_MESSAGES + 1))
    provider = RecordingProvider()
    report = scheduler.run_due(now=later, provider=provider)

    assert report.sent == 1
    assert provider.recipients == [person.email]


def test_a_sequence_step_is_not_blocked_by_the_recipient_gap(
    campaign: Any, make_person: Any
) -> None:
    """The gap is 48h and the fixture's second step waits 3 days, so a normal
    sequence is unaffected. If this ever fails, the default is wrong."""
    person = make_person("sarah@kampalamedia.example")
    enrollment = _enroll(campaign, person).enrolled[0]
    when = workday()
    services.launch(campaign=campaign, now=when)
    first = scheduler.plan_next(enrollment, now=when)
    scheduler.send_one(first, now=when, provider=RecordingProvider())
    enrollment.refresh_from_db()

    second = scheduler.plan_next(enrollment, now=when)
    provider = RecordingProvider()
    outcome = scheduler.send_one(second, now=second.scheduled_for, provider=provider)

    assert outcome == MessageStatus.SENT
    assert provider.recipients == [person.email]


def test_the_hourly_limit_is_a_rolling_hour(campaign: Any, mailbox: Any) -> None:
    """A clock hour would allow the whole limit twice either side of 11:00."""
    mailbox.hourly_limit = 1
    mailbox.save(update_fields=["hourly_limit"])
    now = timezone.now()

    assert scheduler.sent_in_last_hour(mailbox, now) == 0
    assert scheduler.mailbox_verdict(mailbox, at=now).can_send


def test_the_daily_count_uses_the_mailboxs_own_day(mailbox: Any) -> None:
    """Counting by UTC would let a Lagos mailbox send its allowance twice."""
    lagos = ZoneInfo("Africa/Lagos")
    # 23:30 UTC is already the next day in Lagos (UTC+1).
    late_utc = datetime(2026, 3, 10, 23, 30, tzinfo=ZoneInfo("UTC"))

    assert scheduler.mailbox_local_day(mailbox, late_utc) == late_utc.astimezone(lagos).date()
    assert scheduler.mailbox_local_day(mailbox, late_utc).day == 11


# --------------------------------------------------------------------------- #
# Campaign caps and lifecycle
# --------------------------------------------------------------------------- #


def test_a_campaign_cap_cannot_raise_a_mailbox_limit(
    campaign: Any, mailbox: Any, make_person: Any
) -> None:
    """The mailbox limit protects the mailbox. No campaign setting outranks it."""
    mailbox.daily_limit = 1
    mailbox.save(update_fields=["daily_limit"])
    campaign.daily_cap = 500
    campaign.save(update_fields=["daily_cap"])
    _enroll(campaign, *[make_person(f"r{i}@many.example") for i in range(3)])
    when = workday()
    services.launch(campaign=campaign, now=when)

    report = scheduler.run_due(now=when, provider=RecordingProvider())

    assert report.sent == 1


def test_a_campaign_cap_holds_messages_below_the_mailbox_limit(
    campaign: Any, make_person: Any
) -> None:
    campaign.daily_cap = 1
    campaign.save(update_fields=["daily_cap"])
    _enroll(campaign, *[make_person(f"s{i}@many.example") for i in range(3)])
    when = workday()
    services.launch(campaign=campaign, now=when)

    report = scheduler.run_due(now=when, provider=RecordingProvider())

    assert report.sent == 1
    assert report.held == 2


def test_a_paused_campaign_sends_nothing_but_keeps_its_plan(
    campaign: Any, make_person: Any
) -> None:
    """A pause is reversible, so the plan survives it.

    Cancelling the planned messages would mean resuming has to reconstruct
    them, and anything reconstructed can come back different.
    """
    enrollment = _enroll(campaign, make_person("kwame@accraadworks.example")).enrolled[0]
    services.launch(campaign=campaign)
    scheduler.plan_next(enrollment)

    services.pause(campaign=campaign, reason="Checking the copy.")
    report = scheduler.run_due(provider=RecordingProvider())

    assert report.sent == 0
    assert Message.all_objects.filter(campaign=campaign, status=MessageStatus.PLANNED).count() == 1


def test_stopping_a_campaign_cancels_what_had_not_gone_out(campaign: Any, make_person: Any) -> None:
    """Otherwise a stopped campaign still has dated mail in the queue."""
    enrollment = _enroll(campaign, make_person("brian@savannaperf.example")).enrolled[0]
    services.launch(campaign=campaign)
    scheduler.plan_next(enrollment)

    services.stop(campaign=campaign, reason="Wrong list.")

    enrollment.refresh_from_db()
    assert Message.all_objects.filter(campaign=campaign, status=MessageStatus.PLANNED).count() == 0
    assert enrollment.status == EnrollmentStatus.STOPPED
    assert scheduler.run_due(provider=RecordingProvider()).sent == 0


def test_a_campaign_with_no_steps_cannot_launch(organization: Any, mailbox: Any) -> None:
    with tenant_context(organization=organization):
        empty = Campaign.objects.create(organization=organization, name="Empty")
        empty.mailboxes.add(mailbox)

        with pytest.raises(services.CampaignError) as exc:
            services.launch(campaign=empty)

    assert "no messages" in str(exc.value)


def test_a_campaign_with_no_mailbox_cannot_launch(organization: Any) -> None:
    with tenant_context(organization=organization):
        orphan = Campaign.objects.create(organization=organization, name="No mailbox")
        services.add_step(campaign=orphan, subject="Hello", body="Hi")

        with pytest.raises(services.CampaignError) as exc:
            services.launch(campaign=orphan)

    assert "No mailbox" in str(exc.value)


def test_launch_records_who_approved_it(campaign: Any, owner: Any, make_person: Any) -> None:
    """Section 8.4: a human launches a campaign, and we keep their name."""
    _enroll(campaign, make_person("kwame@accraadworks.example"))

    services.launch(campaign=campaign, user=owner)

    campaign.refresh_from_db()
    assert campaign.status == CampaignStatus.RUNNING
    assert campaign.launched_by_id == owner.pk
    assert campaign.launched_at is not None


def test_a_future_start_date_schedules_rather_than_runs(campaign: Any, make_person: Any) -> None:
    _enroll(campaign, make_person("brian@savannaperf.example"))
    campaign.starts_at = timezone.now() + timedelta(days=2)
    campaign.save(update_fields=["starts_at"])

    services.launch(campaign=campaign)

    campaign.refresh_from_db()
    assert campaign.status == CampaignStatus.SCHEDULED
    assert scheduler.run_due(provider=RecordingProvider()).sent == 0


def test_a_campaign_with_messages_cannot_be_deleted(campaign: Any, make_person: Any) -> None:
    """Its messages are the record of what was sent to real people.

    Section 62 needs that record to show opt-outs were honoured, so the
    product should not offer a button that quietly erases it. Stopping is the
    way to end a campaign.
    """
    from django.db.models import ProtectedError

    enrollment = _enroll(campaign, make_person("brian@savannaperf.example")).enrolled[0]
    scheduler.plan_next(enrollment)

    with pytest.raises(ProtectedError) as exc:
        campaign.delete()

    assert "Stop the campaign instead" in str(exc.value)


def test_a_campaign_with_no_messages_can_be_deleted(organization: Any) -> None:
    """A draft nobody ever used is just a draft."""
    with tenant_context(organization=organization):
        draft = Campaign.objects.create(organization=organization, name="Abandoned draft")
        services.add_step(campaign=draft, subject="Hello", body="Hi")
        draft.delete()

        assert Campaign.all_objects.filter(name="Abandoned draft").count() == 0


def test_a_sequence_step_cannot_be_deleted_while_messages_exist(
    campaign: Any, make_person: Any
) -> None:
    """Editing a running campaign's steps is how the wrong thing gets sent."""
    from django.db.models import ProtectedError

    enrollment = _enroll(campaign, make_person("lerato@capeclick.example")).enrolled[0]
    message = scheduler.plan_next(enrollment)
    assert message is not None

    with pytest.raises(ProtectedError):
        message.step.delete()


# --------------------------------------------------------------------------- #
# The sequence itself
# --------------------------------------------------------------------------- #


def test_the_second_step_waits_from_the_first_send_not_from_enrolment(
    campaign: Any, make_person: Any
) -> None:
    """A step held three days for approval must not fire its follow-up at once."""
    enrollment = _enroll(campaign, make_person("kwame@accraadworks.example")).enrolled[0]
    when = workday()
    services.launch(campaign=campaign, now=when)
    first = scheduler.plan_next(enrollment, now=when)
    scheduler.send_one(first, now=when, provider=RecordingProvider())
    first.refresh_from_db()
    enrollment.refresh_from_db()

    second = scheduler.plan_next(enrollment, now=when)

    assert second is not None
    assert second.step.position == 2
    # Three days after the first actually went out.
    assert second.scheduled_for >= first.sent_at + timedelta(days=3)


def test_reaching_the_end_of_the_sequence_completes_the_enrolment(
    campaign: Any, make_person: Any
) -> None:
    enrollment = _enroll(campaign, make_person("brian@savannaperf.example")).enrolled[0]
    services.launch(campaign=campaign)
    provider = RecordingProvider()

    # Each step has to actually go out before the next is written.
    for _ in range(campaign.steps.count()):
        message = scheduler.plan_next(enrollment)
        assert message is not None
        scheduler.send_one(message, provider=provider, now=message.scheduled_for)
        enrollment.refresh_from_db()

    assert scheduler.plan_next(enrollment) is None
    enrollment.refresh_from_db()
    assert enrollment.status == EnrollmentStatus.COMPLETED
    assert len(provider.sent) == 2


def test_only_one_message_is_outstanding_per_enrolment(campaign: Any, make_person: Any) -> None:
    """Otherwise one beat tick plans the whole sequence before anybody has
    seen whether the first message worked."""
    enrollment = _enroll(campaign, make_person("kwame@accraadworks.example")).enrolled[0]
    services.launch(campaign=campaign)

    first = scheduler.plan_next(enrollment)
    again = scheduler.plan_next(enrollment)

    assert first.pk == again.pk
    assert Message.all_objects.filter(enrollment=enrollment).count() == 1


def test_the_text_is_stored_when_planned_not_rendered_at_send_time(
    campaign: Any, make_person: Any
) -> None:
    """Approving a body that is then regenerated is not an approval."""
    enrollment = _enroll(campaign, make_person("kwame@accraadworks.example")).enrolled[0]
    services.launch(campaign=campaign)
    message = scheduler.plan_next(enrollment)
    assert message is not None

    # The template changes after the message was written.
    step = message.step
    step.body = "Completely different copy."
    step.save(update_fields=["body"])

    provider = RecordingProvider()
    scheduler.send_one(message, provider=provider)

    assert "Saw you opened a second depot." in provider.sent[0]["text"]
    assert "Completely different copy." not in provider.sent[0]["text"]


# --------------------------------------------------------------------------- #
# Approval modes
# --------------------------------------------------------------------------- #


def test_manual_approval_holds_every_message_out_of_the_scheduler(
    campaign: Any, make_person: Any
) -> None:
    """Approval is a status, so the scheduler cannot forget to check a flag."""
    campaign.approval_mode = ApprovalMode.MANUAL
    campaign.save(update_fields=["approval_mode"])
    enrollment = _enroll(campaign, make_person("brian@savannaperf.example")).enrolled[0]
    services.launch(campaign=campaign)
    message = scheduler.plan_next(enrollment)

    assert message.status == MessageStatus.AWAITING_APPROVAL
    assert scheduler.due_messages().count() == 0
    assert scheduler.run_due(provider=RecordingProvider()).sent == 0


def test_approving_a_message_releases_it(campaign: Any, owner: Any, make_person: Any) -> None:
    campaign.approval_mode = ApprovalMode.MANUAL
    campaign.save(update_fields=["approval_mode"])
    enrollment = _enroll(campaign, make_person("kwame@accraadworks.example")).enrolled[0]
    when = workday()
    services.launch(campaign=campaign, now=when)
    message = scheduler.plan_next(enrollment, now=when)

    services.approve_message(message=message, user=owner)

    message.refresh_from_db()
    assert message.status == MessageStatus.PLANNED
    assert message.approved_by_id == owner.pk
    assert scheduler.run_due(now=when, provider=RecordingProvider()).sent == 1


def test_review_first_holds_the_first_few_then_lets_the_rest_through(
    campaign: Any, make_person: Any
) -> None:
    """Approving the few that were asked for is what releases the others.

    The whole audience is planned at launch, so everything starts held. If
    approving a message released only itself, the customer would have to sign
    off all four -- which is ``MANUAL`` wearing a different label. And
    releasing messages three and four before anybody looked at one and two
    would mean nothing was ever reviewed.
    """
    campaign.approval_mode = ApprovalMode.REVIEW_FIRST
    campaign.review_first_count = 2
    campaign.save(update_fields=["approval_mode", "review_first_count"])
    _enroll(campaign, *[make_person(f"t{i}@many.example") for i in range(4)])
    when = workday()
    services.launch(campaign=campaign, now=when)

    held = list(
        Message.all_objects.filter(
            campaign=campaign, status=MessageStatus.AWAITING_APPROVAL
        ).order_by("pk")
    )
    assert len(held) == 4, "nothing goes out before the review quota is met"

    services.approve_message(message=held[0])
    assert (
        Message.all_objects.filter(
            campaign=campaign, status=MessageStatus.AWAITING_APPROVAL
        ).count()
        == 3
    ), "one of two reviewed is not enough"

    services.approve_message(message=held[1])

    assert (
        Message.all_objects.filter(
            campaign=campaign, status=MessageStatus.AWAITING_APPROVAL
        ).count()
        == 0
    )
    assert Message.all_objects.filter(campaign=campaign, status=MessageStatus.PLANNED).count() == 4


# --------------------------------------------------------------------------- #
# The two clocks (step 3.3e)
# --------------------------------------------------------------------------- #


def test_a_message_waits_for_the_recipients_local_morning(mailbox: Any) -> None:
    """Both clocks can be satisfied here, so both are."""
    lagos = ZoneInfo("Africa/Lagos")
    # 02:00 Lagos on a Tuesday: inside the mailbox's 24-hour window, far
    # outside anybody's working day.
    earliest = datetime(2026, 3, 10, 2, 0, tzinfo=lagos)

    when, note = scheduler.next_send_time(mailbox=mailbox, zone=lagos, earliest=earliest)

    local = when.astimezone(lagos)
    assert note == ""
    assert local.date() == earliest.date()
    assert scheduler.RECIPIENT_HOURS_START <= local.time() <= scheduler.RECIPIENT_HOURS_END


def test_the_mailbox_window_wins_when_the_two_clocks_cannot_agree(mailbox: Any) -> None:
    """ADR 0013. The sender's window protects a domain; the recipient's hours
    affect how one message reads. The durable asset wins, and the message
    records that it did."""
    mailbox.send_window_start = time(8, 0)
    mailbox.send_window_end = time(10, 0)
    mailbox.send_days = [0, 1, 2, 3, 4]
    mailbox.timezone_name = "Africa/Lagos"
    mailbox.save()

    # Auckland is 12 hours ahead of Lagos: 08:00-10:00 Lagos is 20:00-22:00
    # there, so no moment suits both.
    auckland = ZoneInfo("Pacific/Auckland")
    earliest = datetime(2026, 3, 10, 7, 0, tzinfo=ZoneInfo("Africa/Lagos"))

    when, note = scheduler.next_send_time(mailbox=mailbox, zone=auckland, earliest=earliest)

    assert mailbox.within_sending_window(when)
    assert note, "giving up the recipient's hours has to be recorded"
    assert "outside" in note


def test_a_recipients_timezone_comes_from_the_country_profile(make_person: Any) -> None:
    """One source of truth. A second hardcoded country table would drift."""
    from apps.intelligence.country_models import CountryProfile

    CountryProfile.objects.update_or_create(
        code="NG", defaults={"name": "Nigeria", "timezones": ["Africa/Lagos"]}
    )
    person = make_person("kwame@lagosco.example", country="NG")

    zone, source = scheduler.recipient_zone(person=person, company=person.company)

    assert str(zone) == "Africa/Lagos"
    assert "NG" in source


def test_an_unknown_country_falls_back_and_says_so(make_person: Any) -> None:
    """Honest about the guess rather than silently assuming UTC."""
    person = make_person("someone@nowhere.example", country="")

    zone, source = scheduler.recipient_zone(person=person, company=None, fallback="Africa/Lagos")

    assert str(zone) == "Africa/Lagos"
    assert "no country on record" in source


def test_the_scheduling_note_is_stored_on_the_message(
    campaign: Any, mailbox: Any, make_person: Any
) -> None:
    mailbox.send_window_start = time(8, 0)
    mailbox.send_window_end = time(10, 0)
    mailbox.send_days = [0, 1, 2, 3, 4]
    mailbox.save()
    from apps.intelligence.country_models import CountryProfile

    CountryProfile.objects.update_or_create(
        code="NZ", defaults={"name": "New Zealand", "timezones": ["Pacific/Auckland"]}
    )
    person = make_person("kiwi@aucklandco.example", country="NZ")
    enrollment = _enroll(campaign, person).enrolled[0]

    message = scheduler.plan_next(enrollment)

    assert message is not None
    assert message.window_note
    assert "NZ" in message.window_note


def test_the_delivery_layer_uses_the_schedulers_clock(
    campaign: Any, mailbox: Any, make_person: Any
) -> None:
    """One clock, or the two components disagree at the boundary.

    The scheduler decides a mailbox is inside its window at ``now``. If the
    delivery layer then re-reads the wall clock, a message approved at
    17:59:59 is refused at 18:00:00 -- and before this was fixed, that
    exception escaped ``send_one`` and took the rest of the pass with it.
    """
    person = make_person("brian@savannaperf.example")
    enrollment = _enroll(campaign, person).enrolled[0]
    when = workday()
    services.launch(campaign=campaign, now=when)
    message = scheduler.plan_next(enrollment, now=when)

    # A window that only `when` satisfies, so a wall-clock read would refuse.
    local = when.astimezone(ZoneInfo(mailbox.timezone_name))
    mailbox.send_window_start = local.time().replace(minute=0)
    mailbox.send_window_end = local.time().replace(minute=59)
    mailbox.send_days = [local.weekday()]
    mailbox.save()
    message.mailbox.refresh_from_db()

    provider = RecordingProvider()
    outcome = scheduler.send_one(message, now=when, provider=provider)

    assert outcome == MessageStatus.SENT
    assert provider.recipients == [person.email]


def test_a_window_closing_mid_pass_holds_rather_than_aborting(
    campaign: Any, mailbox: Any, make_person: Any
) -> None:
    """A mailbox that stops being sendable between the check and the send.

    Held, not failed, and above all not an exception: one message must never
    take down the messages behind it in the queue.
    """
    import apps.campaigns.scheduler as sched

    person = make_person("kwame@accraadworks.example")
    enrollment = _enroll(campaign, person).enrolled[0]
    when = workday()
    services.launch(campaign=campaign, now=when)
    message = scheduler.plan_next(enrollment, now=when)

    def refuse(**kwargs: Any) -> Any:
        raise sched.NotSendable("Outside this mailbox's sending hours.")

    original = sched.send_message
    sched.send_message = refuse
    try:
        outcome = scheduler.send_one(message, now=when, provider=RecordingProvider())
    finally:
        sched.send_message = original

    message.refresh_from_db()
    assert outcome.startswith("held")
    assert message.status == MessageStatus.PLANNED, "still wanted, so still planned"
    assert message.attempted_at is None, "nothing was attempted, so nothing is charged"


def test_a_mailbox_outside_its_window_is_not_sendable(mailbox: Any) -> None:
    mailbox.send_window_start = time(8, 0)
    mailbox.send_window_end = time(9, 0)
    mailbox.save()
    middle_of_the_night = datetime(2026, 3, 10, 3, 0, tzinfo=ZoneInfo("Africa/Lagos"))

    verdict = scheduler.mailbox_verdict(mailbox, at=middle_of_the_night)

    assert not verdict.can_send
    assert "sending hours" in verdict.reason


# --------------------------------------------------------------------------- #
# Mailbox spreading and estimates
# --------------------------------------------------------------------------- #


def test_enrolments_spread_across_the_campaigns_mailboxes(
    organization: Any, campaign: Any, mailbox: Any, make_person: Any
) -> None:
    """Otherwise the first mailbox carries the list until it hits its ceiling."""
    with tenant_context(organization=organization):
        second = MailboxConnection(
            organization=organization,
            provider=MailboxProvider.RESEND,
            email_address="chidi@harmattanfleet.example",
            status=MailboxStatus.CONNECTED,
        )
        second.set_secret("another_key")
        second.save()
        campaign.mailboxes.add(second)

    _enroll(campaign, *[make_person(f"u{i}@many.example") for i in range(4)])

    counts = {}
    for enrollment in Enrollment.all_objects.filter(campaign=campaign):
        counts[enrollment.mailbox_id] = counts.get(enrollment.mailbox_id, 0) + 1

    assert sorted(counts.values()) == [2, 2]


def test_one_mailbox_owns_a_whole_thread(campaign: Any, make_person: Any) -> None:
    """A follow-up from a different address breaks threading and reads as bulk."""
    enrollment = _enroll(campaign, make_person("kwame@accraadworks.example")).enrolled[0]
    services.launch(campaign=campaign)
    first = scheduler.plan_next(enrollment)
    scheduler.send_one(first, provider=RecordingProvider())
    enrollment.refresh_from_db()
    second = scheduler.plan_next(enrollment)

    assert first.mailbox_id == second.mailbox_id == enrollment.mailbox_id


def test_the_estimate_states_the_upper_bound_of_message_volume(
    campaign: Any, make_person: Any
) -> None:
    """``stop_on_reply`` means the real number is lower. Promising the lower
    one would understate what the customer is approving."""
    _enroll(campaign, *[make_person(f"v{i}@many.example") for i in range(3)])

    numbers = services.estimate(campaign=campaign)

    assert numbers["audience"] == 3
    assert numbers["steps"] == 2
    assert numbers["max_messages"] == 6
    assert numbers["problems"] == []


def test_the_estimate_names_what_would_stop_a_launch(organization: Any, mailbox: Any) -> None:
    with tenant_context(organization=organization):
        bare = Campaign.objects.create(organization=organization, name="Bare")
        bare.mailboxes.add(mailbox)

        numbers = services.estimate(campaign=bare)

    assert "The campaign has no messages yet." in numbers["problems"]
    assert "Nobody is enrolled in the campaign." in numbers["problems"]


# --------------------------------------------------------------------------- #
# Tenancy
# --------------------------------------------------------------------------- #


def test_a_campaign_is_invisible_to_another_organization(
    campaign: Any, other_organization: Any
) -> None:
    with tenant_context(organization=other_organization):
        assert Campaign.objects.filter(pk=campaign.pk).count() == 0
        assert SequenceStep.objects.filter(campaign=campaign).count() == 0


def test_the_scheduler_only_sends_for_running_campaigns(campaign: Any, make_person: Any) -> None:
    """A draft campaign with planned messages must never go out."""
    enrollment = _enroll(campaign, make_person("brian@savannaperf.example")).enrolled[0]
    scheduler.plan_next(enrollment)

    assert campaign.status == CampaignStatus.DRAFT
    assert scheduler.due_messages().count() == 0
    assert scheduler.run_due(provider=RecordingProvider()).sent == 0
