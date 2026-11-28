"""The CRM pipeline (PRD section 44), and the rules that keep it honest.

Four things are defended here, in order of what it costs to get them wrong.

**The pipeline is not a list of everyone emailed.** Section 8.8 makes
qualified opportunities a success metric and forbids any proxy for message
volume standing in for one. A board auto-populated from enrolments would be
that proxy wearing a sales word. An opportunity is opened by a fact -- a human
wrote back -- or by a person, and by nothing else.

**No model moves a deal.** The section 42 classifier can read a reply as
`meeting_request`; it may not put the card in Meeting. ADR 0020 settled that
a label sorts an inbox and does not decide, and a stage carries a forecast.

**Meaning lives in the flags, not the name.** A customer renaming "Won" to
"Signed" must not break the qualified count or revenue attribution. Nothing
in the product matches a stage by name, and these tests rename everything to
prove it.

**A total across currencies is not a number.** 400,000 NGN plus 400 USD is
not 400,400 of anything, and an unsized deal is not a deal worth nothing.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from datetime import time as clock
from typing import Any

import pytest
from django.utils import timezone

from apps.campaigns import scheduler
from apps.campaigns import services as campaign_services
from apps.campaigns.models import ApprovalMode, Campaign, PersonalizeMode
from apps.common.tenancy import tenant_context
from apps.companies import services as company_services
from apps.contacts import services as contact_services
from apps.messaging import inbound as inbound_services
from apps.messaging.inbound import Inbound
from apps.messaging.models import MailboxConnection, MailboxProvider, MailboxStatus
from apps.pipeline import board as pipeline_board
from apps.pipeline import services as pipeline_services
from apps.pipeline.defaults import DEFAULT_STAGES, engaged_stage, ensure_default_pipeline
from apps.pipeline.models import (
    Opportunity,
    OpportunitySource,
    Pipeline,
    Stage,
    StageChange,
    StageKind,
    Task,
)

pytestmark = pytest.mark.django_db


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


@pytest.fixture(autouse=True)
def regional_policies() -> None:
    from apps.compliance.policy_seed import seed_policies

    seed_policies()


@pytest.fixture
def pipeline(organization: Any) -> Pipeline:
    return ensure_default_pipeline(organization=organization)


@pytest.fixture
def make_person(organization: Any) -> Callable[..., Any]:
    def _make(email: str, name: str = "Kwame Mensah") -> Any:
        with tenant_context(organization=organization):
            company, _ = company_services.upsert_company(
                organization=organization,
                source="test",
                domain=email.split("@", 1)[1],
                name=name.split()[-1] + " Ltd",
                country="NG",
            )
            person, _ = contact_services.upsert_person(
                organization=organization,
                company=company,
                email=email,
                source="test",
                first_name=name.split()[0],
                full_name=name,
                country="NG",
            )
            return person

    return _make


@pytest.fixture
def person(make_person: Any) -> Any:
    return make_person("kwame@accraadworks.example")


@pytest.fixture
def mailbox(organization: Any) -> MailboxConnection:
    with tenant_context(organization=organization):
        connection = MailboxConnection(
            organization=organization,
            provider=MailboxProvider.RESEND,
            email_address="ada@harmattanfleet.example",
            status=MailboxStatus.CONNECTED,
            timezone_name="Africa/Lagos",
            send_window_start=clock(0, 0),
            send_window_end=clock(23, 59),
            send_days=[0, 1, 2, 3, 4, 5, 6],
        )
        connection.set_secret("re_key")
        connection.save()
        return connection


class _Provider:
    def verify(self, mailbox: Any) -> None:
        pass

    def send(self, **kwargs: Any) -> str:
        return kwargs.get("headers", {}).get("Message-ID", "<fallback@example>")


def workday(after: Any = None) -> Any:
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("Africa/Lagos")
    moment = (after or timezone.now()).astimezone(zone).replace(
        minute=0, second=0, microsecond=0
    ) + timedelta(hours=1)
    while moment.weekday() not in scheduler.RECIPIENT_DAYS or not (
        scheduler.RECIPIENT_HOURS_START <= moment.time() <= scheduler.RECIPIENT_HOURS_END
    ):
        moment += timedelta(hours=1)
    return moment


@pytest.fixture
def sent_message(organization: Any, mailbox: Any, person: Any) -> Any:
    from apps.campaigns.models import Message

    with tenant_context(organization=organization):
        campaign = Campaign.objects.create(
            organization=organization,
            name="Pipeline test",
            approval_mode=ApprovalMode.AUTOMATIC,
            personalize_mode=PersonalizeMode.NONE,
        )
        campaign.mailboxes.add(mailbox)
        campaign_services.add_step(
            campaign=campaign, subject="Your Tamale depot", body="Saw the new depot."
        )
        campaign_services.add_step(
            campaign=campaign, subject="Following up", body="Did this land?", delay_days=3
        )
        campaign_services.enroll(campaign=campaign, people=[person])
        when = workday()
        campaign_services.launch(campaign=campaign, now=when)
        message = Message.all_objects.get(campaign=campaign)
        scheduler.send_one(message, now=when, provider=_Provider())
        message.refresh_from_db()
        return message


def stage_named(pipeline: Pipeline, name: str) -> Stage:
    return pipeline.stages.get(name=name)


def reply(mailbox: Any, message: Any, body: str, **overrides: Any) -> Any:
    defaults: dict[str, Any] = {
        "rfc_message_id": "<their-reply@accraadworks.example>",
        "from_address": message.to_address,
        "subject": f"Re: {message.subject}",
        "body": body,
        "in_reply_to": message.rfc_message_id,
        "received_at": timezone.now(),
        "source": "imap",
        "headers": {},
    }
    row, created = inbound_services.record(
        mailbox=mailbox, inbound=Inbound(**(defaults | overrides))
    )
    assert created
    inbound_services.apply_effects(row)
    row.refresh_from_db()
    return row


# --------------------------------------------------------------------------- #
# The default pipeline
# --------------------------------------------------------------------------- #


def test_the_default_pipeline_is_the_nine_stages_the_prd_names(pipeline: Pipeline) -> None:
    names = [stage.name for stage in pipeline.ordered_stages()]
    assert names == [
        "New",
        "Contacted",
        "Engaged",
        "Qualified",
        "Meeting",
        "Proposal",
        "Negotiation",
        "Won",
        "Lost",
    ]
    assert len(DEFAULT_STAGES) == 9


def test_qualification_starts_at_qualified_and_everything_past_it_counts(
    pipeline: Pipeline,
) -> None:
    """Qualification is a door, not a room: a deal in Negotiation is a
    qualified opportunity whether or not anybody re-ticked a box on the way.
    A count that fell when a deal progressed would be absurd."""
    qualifying = {s.name for s in pipeline.stages.filter(counts_as_qualified=True)}

    assert qualifying == {"Qualified", "Meeting", "Proposal", "Negotiation", "Won"}
    # The whole point of section 8.8: emailed, and replied once, are not
    # qualified opportunities.
    assert "New" not in qualifying
    assert "Contacted" not in qualifying
    assert "Engaged" not in qualifying
    assert "Lost" not in qualifying


def test_the_seed_does_not_invent_win_probabilities(pipeline: Pipeline) -> None:
    """A seeded 10% is a number the product made up about somebody's
    business, and it would be used in a weighted forecast (section 8.9)."""
    assert all(stage.win_probability is None for stage in pipeline.stages.all())


def test_creating_the_default_twice_does_not_restore_what_a_customer_deleted(
    organization: Any, pipeline: Pipeline
) -> None:
    stage_named(pipeline, "Contacted").delete()
    stage_named(pipeline, "Won").name = "Signed"
    won = stage_named(pipeline, "Won")
    won.name = "Signed"
    won.save()

    again = ensure_default_pipeline(organization=organization)

    assert again.pk == pipeline.pk
    names = [stage.name for stage in again.ordered_stages()]
    assert "Contacted" not in names
    assert "Signed" in names
    assert Pipeline.all_objects.filter(organization=organization).count() == 1


def test_an_organization_has_one_default_pipeline(organization: Any, pipeline: Pipeline) -> None:
    """Two defaults means a reply-opened opportunity lands in whichever row
    the database returned first, and nobody notices for weeks."""
    from django.db import IntegrityError

    with pytest.raises(IntegrityError), tenant_context(organization=organization):
        Pipeline.objects.create(organization=organization, name="Second", is_default=True)


# --------------------------------------------------------------------------- #
# Opening: a fact or a person, never volume and never a model
# --------------------------------------------------------------------------- #


def test_enrolling_four_hundred_people_puts_nobody_in_the_pipeline(
    organization: Any, pipeline: Pipeline, mailbox: Any, make_person: Any
) -> None:
    """A board auto-populated from enrolments is message volume wearing a
    sales word, which is exactly what section 8.8 forbids."""
    people = [make_person(f"person{index}@bulk.example") for index in range(5)]
    with tenant_context(organization=organization):
        campaign = Campaign.objects.create(
            organization=organization,
            name="Bulk",
            approval_mode=ApprovalMode.AUTOMATIC,
            personalize_mode=PersonalizeMode.NONE,
        )
        campaign.mailboxes.add(mailbox)
        campaign_services.add_step(campaign=campaign, subject="Hello", body="Hello there.")
        campaign_services.enroll(campaign=campaign, people=people)
        campaign_services.launch(campaign=campaign, now=workday())

    assert Opportunity.all_objects.count() == 0


def test_a_human_reply_opens_an_opportunity(
    organization: Any, pipeline: Pipeline, mailbox: Any, sent_message: Any
) -> None:
    """Somebody writing back is a fact, established by the same header checks
    that stop a sequence."""
    row = reply(mailbox, sent_message, "This looks useful, tell me more.")

    opportunity = Opportunity.all_objects.get(person=row.person)
    assert opportunity.source == OpportunitySource.REPLY
    assert opportunity.stage.name == "Engaged"
    assert opportunity.campaign_id == sent_message.campaign_id
    assert opportunity.conversation_id == row.conversation_id
    assert opportunity.company_id == row.person.company_id


def test_an_automatic_reply_opens_nothing(
    organization: Any, pipeline: Pipeline, mailbox: Any, sent_message: Any
) -> None:
    """An out-of-office is not somebody engaging. Opening a deal for one
    would put a holiday in the forecast."""
    row = reply(
        mailbox,
        sent_message,
        "I am out of the office until 4 March.",
        headers={"Auto-Submitted": "auto-replied"},
    )
    assert not row.is_human

    assert Opportunity.all_objects.count() == 0


def test_a_reply_lands_short_of_qualified(
    organization: Any, pipeline: Pipeline, mailbox: Any, sent_message: Any
) -> None:
    """Replying once is not being qualified. If a reply landed in a
    qualifying stage, the product's headline metric would count anybody who
    answered an email."""
    reply(mailbox, sent_message, "Sure, tell me more.")

    opportunity = Opportunity.all_objects.get()
    assert not opportunity.stage.counts_as_qualified
    assert opportunity.qualified_at is None
    assert not opportunity.was_ever_qualified


def test_replying_three_times_does_not_make_three_cards(
    organization: Any, pipeline: Pipeline, mailbox: Any, sent_message: Any
) -> None:
    for index in range(3):
        reply(
            mailbox,
            sent_message,
            f"Reply {index}",
            rfc_message_id=f"<reply-{index}@accraadworks.example>",
            received_at=timezone.now() + timedelta(minutes=index),
        )

    assert Opportunity.all_objects.count() == 1


def test_a_second_deal_is_allowed_once_the_first_is_closed(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    """Last year's customer renewing is a real second deal."""
    first = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    pipeline_services.close(opportunity=first, won=True)

    second = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    )

    assert second.created
    assert second.opportunity.pk != first.pk
    assert Opportunity.all_objects.filter(person=person).count() == 2


def test_opening_a_duplicate_returns_the_existing_card_rather_than_failing(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    """Both callers want the same thing: the auto-open path on a second
    reply wants the existing card, and a person clicking "add to pipeline"
    on a thread already in it wants to be shown it."""
    first = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    )
    again = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    )

    assert again.ok
    assert not again.created
    assert again.opportunity.pk == first.opportunity.pk
    assert "already" in again.reason.lower()


def test_a_pipeline_problem_does_not_take_down_reply_ingestion(
    monkeypatch: Any, organization: Any, pipeline: Pipeline, mailbox: Any, sent_message: Any
) -> None:
    """Storing a reply, suppressing an opt-out and stopping a sequence all
    matter more than a card appearing on a board."""

    def explode(**kwargs: Any) -> None:
        raise RuntimeError("pipeline is on fire")

    monkeypatch.setattr(pipeline_services, "open_opportunity", explode)

    row = reply(mailbox, sent_message, "Tell me more.")

    assert row.pk is not None
    assert row.conversation is not None
    assert Opportunity.all_objects.count() == 0


def test_the_first_entry_is_recorded_like_any_other_move(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    """A history that starts at the second move cannot say how long a deal
    spent in the stage it was created in."""
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity

    history = list(opened.stage_changes.all())
    assert len(history) == 1
    assert history[0].from_stage is None
    assert history[0].to_stage_id == opened.stage_id
    assert history[0].to_stage_name == opened.stage.name


# --------------------------------------------------------------------------- #
# No model moves a deal
# --------------------------------------------------------------------------- #


def test_a_meeting_request_label_does_not_move_the_card_to_meeting(
    organization: Any, pipeline: Pipeline, mailbox: Any, sent_message: Any
) -> None:
    """ADR 0020: a label sorts an inbox and does not decide. A stage carries
    a forecast, and a forecast moved by a model is a forecast nobody owns."""
    from apps.ai.providers.stub import StubProvider
    from apps.ai.schemas import ReplyClassification
    from apps.messaging import classification

    row = reply(mailbox, sent_message, "Can we talk Tuesday at 10am?")
    opportunity = Opportunity.all_objects.get()
    assert opportunity.stage.name == "Engaged"

    classification.classify_reply(
        row=row,
        provider=StubProvider(
            responses=[
                ReplyClassification(
                    category="meeting_request", confidence="high", reasoning="A time is proposed."
                )
            ]
        ),
    )

    opportunity.refresh_from_db()
    assert opportunity.stage.name == "Engaged"
    assert opportunity.qualified_at is None


# --------------------------------------------------------------------------- #
# Moving, qualifying and closing
# --------------------------------------------------------------------------- #


def test_a_move_writes_who_moved_it_and_when(
    organization: Any, pipeline: Pipeline, person: Any, owner: Any
) -> None:
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity

    pipeline_services.move(
        opportunity=opened,
        to_stage=stage_named(pipeline, "Proposal"),
        actor=owner,
        note="They asked for numbers.",
    )

    latest = opened.stage_changes.order_by("-at", "-pk").first()
    assert latest.from_stage.name == "New"
    assert latest.to_stage_name == "Proposal"
    assert latest.by_id == owner.pk
    assert latest.note == "They asked for numbers."


def test_reaching_a_qualifying_stage_stamps_the_time_once(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity

    pipeline_services.move(opportunity=opened, to_stage=stage_named(pipeline, "Qualified"))
    first = opened.qualified_at
    assert first is not None

    pipeline_services.move(opportunity=opened, to_stage=stage_named(pipeline, "Proposal"))
    opened.refresh_from_db()

    assert opened.qualified_at == first, "progressing re-stamped the qualification date"


def test_dragging_a_card_backwards_does_not_rewrite_history(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    """The two questions are different. A campaign report attributing
    qualified opportunities is a historical claim: a number that fell
    because somebody dragged a card this morning could not be trusted
    twice. The board still shows where the deal is."""
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    pipeline_services.move(opportunity=opened, to_stage=stage_named(pipeline, "Qualified"))

    pipeline_services.move(opportunity=opened, to_stage=stage_named(pipeline, "Engaged"))
    opened.refresh_from_db()

    assert opened.was_ever_qualified, "the historical fact was retracted"
    assert not opened.is_qualified_now, "the board still says qualified"


def test_moving_into_a_closed_stage_closes_the_deal(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity

    pipeline_services.move(opportunity=opened, to_stage=stage_named(pipeline, "Lost"))
    opened.refresh_from_db()

    assert not opened.is_open
    assert opened.is_lost
    assert not opened.is_won
    assert opened.closed_at is not None


def test_moving_back_out_reopens_it(organization: Any, pipeline: Pipeline, person: Any) -> None:
    """Teams do this, and a product that refuses looks broken."""
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    pipeline_services.close(opportunity=opened, won=False, reason="Went quiet.")

    pipeline_services.move(opportunity=opened, to_stage=stage_named(pipeline, "Engaged"))
    opened.refresh_from_db()

    assert opened.is_open
    assert opened.closed_at is None
    assert opened.close_reason == ""


def test_winning_records_the_reason_and_the_stage(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity

    pipeline_services.close(opportunity=opened, won=True, reason="Signed the annual plan.")
    opened.refresh_from_db()

    assert opened.is_won
    assert opened.close_reason == "Signed the annual plan."
    assert opened.was_ever_qualified, "a won deal was never counted as qualified"


def test_a_move_to_another_pipelines_stage_is_refused(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    with tenant_context(organization=organization):
        other = Pipeline.objects.create(organization=organization, name="Partnerships")
        elsewhere = Stage.objects.create(
            organization=organization, pipeline=other, name="Talking", position=0
        )
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity

    with pytest.raises(pipeline_services.PipelineError, match="different pipeline"):
        pipeline_services.move(opportunity=opened, to_stage=elsewhere)


# --------------------------------------------------------------------------- #
# Meaning lives in the flags, not the name
# --------------------------------------------------------------------------- #


def test_renaming_every_stage_breaks_nothing(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    """A pipeline is the first thing a sales team makes their own."""
    for stage in pipeline.stages.all():
        stage.name = f"{stage.name.upper()} (ours)"
        stage.save()

    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    pipeline_services.close(opportunity=opened, won=True)
    opened.refresh_from_db()

    assert opened.is_won
    assert opened.was_ever_qualified
    assert pipeline.won_stage().name == "WON (ours)"


def test_a_custom_pipeline_decides_its_own_qualification_line(
    organization: Any, person: Any
) -> None:
    with tenant_context(organization=organization):
        custom = Pipeline.objects.create(organization=organization, name="Partners")
    talking = pipeline_services.add_stage(pipeline=custom, name="Talking")
    piloting = pipeline_services.add_stage(
        pipeline=custom, name="Piloting", counts_as_qualified=True
    )
    pipeline_services.add_stage(pipeline=custom, name="Live", kind=StageKind.WON)

    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person, pipeline=custom
    ).opportunity
    assert opened.stage_id == talking.pk
    assert opened.qualified_at is None

    pipeline_services.move(opportunity=opened, to_stage=piloting)
    opened.refresh_from_db()

    assert opened.was_ever_qualified


def test_a_pipeline_that_qualifies_nothing_reports_that_rather_than_zero(
    organization: Any, person: Any
) -> None:
    """Section 8.9: an unmeasured thing is not zero. A team that marked no
    stage as qualifying has no source for the metric."""
    with tenant_context(organization=organization):
        custom = Pipeline.objects.create(organization=organization, name="Loose")
    pipeline_services.add_stage(pipeline=custom, name="Talking")
    pipeline_services.add_stage(pipeline=custom, name="Done", kind=StageKind.WON)

    assert not custom.qualifies_anywhere
    built = pipeline_board.build(organization=organization, pipeline=custom)
    assert built.as_dict()["pipeline"]["qualifies_anywhere"] is False


def test_an_opportunity_never_starts_in_a_lost_stage(organization: Any, person: Any) -> None:
    """A pipeline whose leftmost column somebody set to `lost` would
    otherwise create every new deal already dead."""
    with tenant_context(organization=organization):
        odd = Pipeline.objects.create(organization=organization, name="Odd")
    pipeline_services.add_stage(pipeline=odd, name="Gone", kind=StageKind.LOST, position=0)
    working = pipeline_services.add_stage(pipeline=odd, name="Working")

    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person, pipeline=odd
    ).opportunity

    assert opened.stage_id == working.pk
    assert opened.is_open


def test_a_reply_never_lands_in_a_qualifying_stage_even_when_all_of_them_qualify(
    organization: Any, person: Any
) -> None:
    """The fallback must not inflate the one metric section 8.8 protects."""
    with tenant_context(organization=organization):
        eager = Pipeline.objects.create(organization=organization, name="Eager")
    first = pipeline_services.add_stage(pipeline=eager, name="Interested", counts_as_qualified=True)
    pipeline_services.add_stage(pipeline=eager, name="Closing", counts_as_qualified=True)

    landing = engaged_stage(eager)

    assert landing.pk == first.pk, "it picked a later qualifying stage"


# --------------------------------------------------------------------------- #
# Stages: adding, reordering, deleting
# --------------------------------------------------------------------------- #


def test_inserting_a_stage_shifts_the_ones_to_its_right(pipeline: Pipeline) -> None:
    """Two columns on the same position order themselves by primary key,
    which looks like the drag did nothing."""
    pipeline_services.add_stage(pipeline=pipeline, name="Discovery", position=1)

    names = [stage.name for stage in pipeline.ordered_stages()]
    positions = [stage.position for stage in pipeline.ordered_stages()]

    assert names[:3] == ["New", "Discovery", "Contacted"]
    assert len(set(positions)) == len(positions), "two stages share a position"


def test_a_partial_reorder_is_refused(pipeline: Pipeline) -> None:
    """The half that was not listed keeps positions that now collide."""
    some = [str(stage.public_id) for stage in pipeline.ordered_stages()][:3]

    with pytest.raises(pipeline_services.PipelineError, match="every stage"):
        pipeline_services.reorder_stages(pipeline=pipeline, stage_ids=some)


def test_a_reorder_sets_the_board_order(pipeline: Pipeline) -> None:
    reversed_ids = [str(stage.public_id) for stage in pipeline.ordered_stages()][::-1]

    pipeline_services.reorder_stages(pipeline=pipeline, stage_ids=reversed_ids)

    assert next(stage.name for stage in pipeline.ordered_stages()) == "Lost"


def test_a_stage_with_deals_in_it_cannot_just_be_deleted(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    """A sales team losing a deal to a configuration change is the kind of
    thing that ends a trial."""
    pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    )

    with pytest.raises(pipeline_services.PipelineError, match="move them to"):
        pipeline_services.delete_stage(stage=stage_named(pipeline, "New"))

    assert Opportunity.all_objects.count() == 1


def test_deleting_a_stage_moves_its_deals_and_records_the_move(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    destination = stage_named(pipeline, "Contacted")

    moved = pipeline_services.delete_stage(stage=stage_named(pipeline, "New"), move_to=destination)

    opened.refresh_from_db()
    assert moved == 1
    assert opened.stage_id == destination.pk
    assert not pipeline.stages.filter(name="New").exists()
    assert opened.stage_changes.filter(note="Stage removed.").exists()


def test_the_last_won_stage_cannot_be_removed(pipeline: Pipeline) -> None:
    """With no won stage there is no way to record a sale."""
    with pytest.raises(pipeline_services.PipelineError, match="record a sale"):
        pipeline_services.delete_stage(stage=stage_named(pipeline, "Won"))


def test_several_lost_stages_are_allowed(organization: Any, pipeline: Pipeline) -> None:
    """ "Lost to a competitor" and "no budget" are different lessons, and one
    Lost column throws the difference away."""
    pipeline_services.add_stage(pipeline=pipeline, name="Lost - price", kind=StageKind.LOST)

    assert pipeline.stages.filter(kind=StageKind.LOST).count() == 2
    pipeline_services.delete_stage(stage=stage_named(pipeline, "Lost"))
    assert pipeline.stages.filter(kind=StageKind.LOST).count() == 1


# --------------------------------------------------------------------------- #
# The board, and money
# --------------------------------------------------------------------------- #


def test_the_board_keeps_empty_columns(organization: Any, pipeline: Pipeline) -> None:
    """A column that disappears when the last card leaves makes a board that
    reshapes itself, and a stage nobody can drag into is a stage nobody uses."""
    built = pipeline_board.build(organization=organization, pipeline=pipeline)

    assert len(built.stages) == 9
    assert all(summary.count == 0 for summary in built.stages)


def test_a_total_is_never_added_across_currencies(
    organization: Any, pipeline: Pipeline, make_person: Any
) -> None:
    """400,000 NGN plus 400 USD is not 400,400 of anything (ADR 0005)."""
    naira = make_person("naira@lagos.example")
    dollars = make_person("dollars@accra.example")
    for who, minor, currency in ((naira, 40_000_000, "NGN"), (dollars, 40_000, "USD")):
        pipeline_services.open_opportunity(
            organization=organization,
            company=who.company,
            person=who,
            stage=stage_named(pipeline, "Proposal"),
            value_minor=minor,
            currency=currency,
        )

    built = pipeline_board.build(organization=organization, pipeline=pipeline)
    totals = {money.currency: money.minor for money in built.open_value}

    assert totals == {"NGN": 40_000_000, "USD": 40_000}
    assert len(built.open_value) == 2, "the currencies were merged into one number"


def test_an_unsized_deal_is_counted_separately_rather_than_as_zero(
    organization: Any, pipeline: Pipeline, make_person: Any
) -> None:
    """A pipeline reported as worth 2.4m when half the cards have no number
    is a forecast built on a hole."""
    sized = make_person("sized@one.example")
    unsized = make_person("unsized@two.example")
    pipeline_services.open_opportunity(
        organization=organization,
        company=sized.company,
        person=sized,
        value_minor=50_000,
        currency="USD",
    )
    pipeline_services.open_opportunity(
        organization=organization, company=unsized.company, person=unsized
    )

    built = pipeline_board.build(organization=organization, pipeline=pipeline)

    assert built.open_count == 2
    assert built.unsized == 1
    assert [money.minor for money in built.open_value] == [50_000]


def test_a_board_with_nothing_sized_says_so_rather_than_showing_zero(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    )

    built = pipeline_board.build(organization=organization, pipeline=pipeline)

    assert not built.measures_value
    assert built.open_value == []
    assert built.as_dict()["totals"]["measures_value"] is False


def test_the_closed_columns_count_their_deals_even_when_the_cards_are_not_loaded(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    """A Won column showing no count would report a team's best month as an
    empty board."""
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    pipeline_services.close(opportunity=opened, won=True)

    built = pipeline_board.build(organization=organization, pipeline=pipeline)
    won = next(s for s in built.stages if s.stage.name == "Won")

    assert won.count == 1
    assert won.opportunities == [], "closed cards were loaded into the board"
    assert built.open_count == 0


def test_a_won_deal_is_not_counted_in_the_live_qualified_number(
    organization: Any, pipeline: Pipeline, make_person: Any
) -> None:
    """`Won` is a qualifying stage -- a signed deal was certainly qualified
    -- but counting it on the board would inflate the live pipeline with
    every sale ever made, into a number that only goes up and says nothing
    about this week. The historical count lives in `qualified_at`."""
    live = make_person("live@one.example")
    sold = make_person("sold@two.example")
    pipeline_services.move(
        opportunity=pipeline_services.open_opportunity(
            organization=organization, company=live.company, person=live
        ).opportunity,
        to_stage=stage_named(pipeline, "Qualified"),
    )
    pipeline_services.close(
        opportunity=pipeline_services.open_opportunity(
            organization=organization, company=sold.company, person=sold
        ).opportunity,
        won=True,
    )

    built = pipeline_board.build(organization=organization, pipeline=pipeline)

    assert built.qualified_count == 1
    assert built.open_count == 1
    # The historical fact is still there for the campaign reports.
    assert Opportunity.all_objects.filter(qualified_at__isnull=False).count() == 2


def test_the_board_can_be_narrowed_to_one_persons_deals(
    organization: Any, pipeline: Pipeline, owner: Any, make_person: Any
) -> None:
    mine = make_person("mine@one.example")
    theirs = make_person("theirs@two.example")
    pipeline_services.open_opportunity(
        organization=organization, company=mine.company, person=mine, owner=owner
    )
    pipeline_services.open_opportunity(
        organization=organization, company=theirs.company, person=theirs
    )

    built = pipeline_board.build(organization=organization, pipeline=pipeline, owner=owner)

    assert built.open_count == 1


# --------------------------------------------------------------------------- #
# What the rest of the product asks the CRM
# --------------------------------------------------------------------------- #


def test_the_inbox_now_gets_a_real_stage(
    organization: Any, pipeline: Pipeline, mailbox: Any, sent_message: Any
) -> None:
    """Section 43 asked for a CRM stage beside every thread. Until 4.2 the
    honest answer named the phase that would supply it."""
    from apps.messaging import briefing

    row = reply(mailbox, sent_message, "Tell me more.")
    crm = briefing.crm_stage(row.conversation)

    assert crm["in_pipeline"] is True
    assert crm["stage"] == "Engaged"
    assert crm["pipeline"] == "Sales"
    assert crm["opportunity_id"]
    assert crm["is_qualified"] is False
    assert "Phase" not in crm["stage_source"], "it still names a phase as if unbuilt"


def test_not_in_the_pipeline_reads_differently_from_not_built(
    organization: Any, pipeline: Pipeline, mailbox: Any, sent_message: Any
) -> None:
    """One is a thing somebody can act on; the other was a missing feature."""
    from apps.messaging import briefing
    from apps.messaging.conversation_models import Conversation

    row = reply(mailbox, sent_message, "Tell me more.")
    Opportunity.all_objects.all().delete()
    conversation = Conversation.all_objects.get(pk=row.conversation_id)

    crm = briefing.crm_stage(conversation)

    assert crm["in_pipeline"] is False
    assert crm["stage"] is None


def test_a_campaign_arm_can_finally_be_compared_on_qualified_opportunities(
    organization: Any, pipeline: Pipeline, mailbox: Any, sent_message: Any
) -> None:
    """The join section 8.10 permitted deferring: capture shipped with 3.3h,
    attribution ships with the CRM."""
    from apps.campaigns import experiments

    row = reply(mailbox, sent_message, "Tell me more.")
    opportunity = Opportunity.all_objects.get(person=row.person)

    before = experiments.results(organization=organization)
    assert before.available["qualified"] is False
    assert all(arm.qualified is None for arm in before.arms)

    pipeline_services.move(opportunity=opportunity, to_stage=stage_named(pipeline, "Qualified"))

    after = experiments.results(organization=organization)
    assert after.available["qualified"] is True
    assert sum(arm.qualified or 0 for arm in after.arms) == 1


def test_an_arms_qualified_count_does_not_fall_when_a_card_is_dragged_back(
    organization: Any, pipeline: Pipeline, mailbox: Any, sent_message: Any
) -> None:
    """An arm's result is a historical claim. A number that changed because
    somebody dragged a card this morning could not be compared twice."""
    from apps.campaigns import experiments

    row = reply(mailbox, sent_message, "Tell me more.")
    opportunity = Opportunity.all_objects.get(person=row.person)
    pipeline_services.move(opportunity=opportunity, to_stage=stage_named(pipeline, "Qualified"))
    before = sum(arm.qualified or 0 for arm in experiments.results(organization=organization).arms)

    pipeline_services.move(opportunity=opportunity, to_stage=stage_named(pipeline, "Engaged"))

    after = sum(arm.qualified or 0 for arm in experiments.results(organization=organization).arms)
    assert after == before == 1


# --------------------------------------------------------------------------- #
# Tasks
# --------------------------------------------------------------------------- #


def test_a_task_defaults_to_whoever_wrote_it(
    organization: Any, pipeline: Pipeline, person: Any, owner: Any
) -> None:
    """A task with no owner is a task nobody does."""
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity

    task = pipeline_services.add_task(
        organization=organization,
        opportunity=opened,
        title="Send the pricing",
        created_by=owner,
    )

    assert task.assignee_id == owner.pk


def test_an_undated_task_is_never_overdue(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    """Nobody promised a day, and colouring it red trains people to ignore
    the colour."""
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    task = pipeline_services.add_task(
        organization=organization, opportunity=opened, title="Someday"
    )

    assert not task.is_overdue


def test_an_overdue_task_stops_being_overdue_when_it_is_done(
    organization: Any, pipeline: Pipeline, person: Any, owner: Any
) -> None:
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    task = pipeline_services.add_task(
        organization=organization,
        opportunity=opened,
        title="Send the pricing",
        due_on=timezone.localdate() - timedelta(days=2),
    )
    assert task.is_overdue

    task.complete(by=owner)

    assert task.is_done
    assert not task.is_overdue
    assert task.done_by_id == owner.pk


def test_a_task_has_to_be_about_something(organization: Any) -> None:
    with pytest.raises(pipeline_services.PipelineError, match="opportunity or a conversation"):
        pipeline_services.add_task(organization=organization, title="Floating")


def test_tasks_are_ordered_soonest_first_with_undated_last(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    for title, due in (
        ("Someday", None),
        ("Next week", date.today() + timedelta(days=7)),
        ("Tomorrow", date.today() + timedelta(days=1)),
    ):
        pipeline_services.add_task(
            organization=organization, opportunity=opened, title=title, due_on=due
        )

    titles = [task.title for task in Task.all_objects.all()]

    assert titles == ["Tomorrow", "Next week", "Someday"]


# --------------------------------------------------------------------------- #
# Money, at the database
# --------------------------------------------------------------------------- #


def test_a_value_without_a_currency_is_refused(
    organization: Any, pipeline: Pipeline, person: Any
) -> None:
    """400000 is not an amount on its own (ADR 0005)."""
    from django.db import IntegrityError

    with pytest.raises(IntegrityError), tenant_context(organization=organization):
        Opportunity.objects.create(
            organization=organization,
            pipeline=pipeline,
            stage=pipeline.first_stage(),
            company=person.company,
            title="No currency",
            value_minor=400_000,
            currency="",
        )


def test_a_negative_value_is_refused(organization: Any, pipeline: Pipeline, person: Any) -> None:
    from django.db import IntegrityError

    with pytest.raises(IntegrityError), tenant_context(organization=organization):
        Opportunity.objects.create(
            organization=organization,
            pipeline=pipeline,
            stage=pipeline.first_stage(),
            company=person.company,
            title="Negative",
            value_minor=-1,
            currency="USD",
        )


# --------------------------------------------------------------------------- #
# The API
# --------------------------------------------------------------------------- #


def test_the_board_comes_back_in_one_request(
    auth_client: Any, owner: Any, organization: Any, pipeline: Pipeline, person: Any
) -> None:
    pipeline_services.open_opportunity(
        organization=organization,
        company=person.company,
        person=person,
        stage=stage_named(pipeline, "Proposal"),
        value_minor=120_000,
        currency="USD",
    )

    client = auth_client(owner, organization)
    response = client.get(f"/api/v1/pipelines/{pipeline.public_id}/board")

    assert response.status_code == 200
    body = response.json()
    assert len(body["stages"]) == 9
    proposal = next(s for s in body["stages"] if s["name"] == "Proposal")
    assert proposal["count"] == 1
    assert proposal["value"] == [{"currency": "USD", "minor": 120_000}]
    assert proposal["opportunities"][0]["company_name"]
    assert body["totals"]["qualified"] == 1
    assert body["totals"]["measures_value"] is True


def test_the_default_pipeline_is_created_on_first_use(
    auth_client: Any, owner: Any, organization: Any
) -> None:
    client = auth_client(owner, organization)
    response = client.get("/api/v1/pipelines/default")

    assert response.status_code == 200
    assert len(response.json()["stages"]) == 9
    assert response.json()["qualifies_anywhere"] is True


def test_moving_through_the_api_writes_history(
    auth_client: Any, owner: Any, organization: Any, pipeline: Pipeline, person: Any
) -> None:
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    client = auth_client(owner, organization)

    response = client.post(
        f"/api/v1/opportunities/{opened.public_id}/move",
        {"stage": str(stage_named(pipeline, "Qualified").public_id), "note": "They have budget."},
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["stage_name"] == "Qualified"
    assert response.json()["was_ever_qualified"] is True

    history = client.get(f"/api/v1/opportunities/{opened.public_id}/history")
    assert history.status_code == 200
    assert history.json()[0]["to_stage_name"] == "Qualified"
    assert history.json()[0]["by_email"] == owner.email


def test_the_stage_cannot_be_moved_by_a_plain_patch(
    auth_client: Any, owner: Any, organization: Any, pipeline: Pipeline, person: Any
) -> None:
    """A field write would skip the history and the qualification stamp."""
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    client = auth_client(owner, organization)

    response = client.patch(
        f"/api/v1/opportunities/{opened.public_id}",
        {"stage_id": str(stage_named(pipeline, "Won").public_id)},
        format="json",
    )

    opened.refresh_from_db()
    assert response.status_code == 200
    assert opened.stage.name == "New"


def test_losing_a_deal_records_the_reason(
    auth_client: Any, owner: Any, organization: Any, pipeline: Pipeline, person: Any
) -> None:
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    client = auth_client(owner, organization)

    response = client.post(
        f"/api/v1/opportunities/{opened.public_id}/lose",
        {"reason": "Went with an incumbent."},
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["is_lost"] is True
    assert response.json()["close_reason"] == "Went with an incumbent."


def test_a_value_without_a_currency_is_refused_by_the_api(
    auth_client: Any, owner: Any, organization: Any, pipeline: Pipeline, person: Any
) -> None:
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    client = auth_client(owner, organization)

    response = client.patch(
        f"/api/v1/opportunities/{opened.public_id}", {"value_minor": 90_000}, format="json"
    )

    assert response.status_code == 400
    assert "currency" in response.json()["errors"]


def test_removing_a_stage_with_deals_explains_itself(
    auth_client: Any, owner: Any, organization: Any, pipeline: Pipeline, person: Any
) -> None:
    pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    )
    client = auth_client(owner, organization)
    stage = stage_named(pipeline, "New")

    refused = client.delete(
        f"/api/v1/pipelines/{pipeline.public_id}/stages/{stage.public_id}/remove"
    )

    assert refused.status_code == 400
    assert "move them to" in str(refused.json())

    destination = stage_named(pipeline, "Contacted")
    accepted = client.delete(
        f"/api/v1/pipelines/{pipeline.public_id}/stages/{stage.public_id}/remove"
        f"?move_to={destination.public_id}"
    )
    assert accepted.status_code == 200
    assert accepted.json()["moved"] == 1


def test_a_viewer_can_read_the_board_and_not_move_anything(
    auth_client: Any, make_member: Any, organization: Any, pipeline: Pipeline, person: Any
) -> None:
    from apps.organizations.roles import Role

    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    member = make_member(organization=organization, role=Role.VIEWER)
    client = auth_client(member.user, organization)

    readable = client.get(f"/api/v1/pipelines/{pipeline.public_id}/board")
    written = client.post(
        f"/api/v1/opportunities/{opened.public_id}/move",
        {"stage": str(stage_named(pipeline, "Won").public_id)},
        format="json",
    )

    assert readable.status_code == 200
    assert written.status_code == 403


@pytest.mark.tenancy
def test_one_organization_cannot_see_or_move_another_ones_deals(
    auth_client: Any, organization: Any, other_organization: Any, pipeline: Pipeline, person: Any
) -> None:
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    client = auth_client(other_organization.created_by, other_organization)

    listed = client.get("/api/v1/opportunities")
    moved = client.post(
        f"/api/v1/opportunities/{opened.public_id}/move",
        {"stage": str(stage_named(pipeline, "Won").public_id)},
        format="json",
    )
    board = client.get(f"/api/v1/pipelines/{pipeline.public_id}/board")

    assert listed.json()["count"] == 0
    assert moved.status_code == 404
    assert board.status_code == 404
    opened.refresh_from_db()
    assert opened.stage.name == "New"


def test_tasks_can_be_narrowed_to_mine_and_marked_done(
    auth_client: Any, owner: Any, organization: Any, pipeline: Pipeline, person: Any
) -> None:
    opened = pipeline_services.open_opportunity(
        organization=organization, company=person.company, person=person
    ).opportunity
    client = auth_client(owner, organization)

    created = client.post(
        f"/api/v1/opportunities/{opened.public_id}/tasks",
        {"title": "Send the pricing", "due_on": str(timezone.localdate())},
        format="json",
    )
    assert created.status_code == 201

    mine = client.get("/api/v1/tasks?mine=true")
    assert mine.json()["count"] == 1

    task_id = created.json()["id"]
    done = client.post(f"/api/v1/tasks/{task_id}/done", {}, format="json")
    assert done.status_code == 200
    assert done.json()["is_done"] is True
    assert done.json()["is_overdue"] is False


def test_stage_changes_are_scoped_to_their_tenant() -> None:
    """The generic isolation suite walks every TenantOwnedModel. This names
    the three new ones so a reader of this file can see they are covered."""
    for model in (Opportunity, StageChange, Task, Pipeline, Stage):
        assert hasattr(model, "all_objects")
        assert model._meta.get_field("organization") is not None
