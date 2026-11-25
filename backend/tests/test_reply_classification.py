"""Reply classification (PRD section 42), and what it is not allowed to do.

The feature is twelve labels on an arrived reply. The risk is not that a label
is wrong -- it will sometimes be wrong -- but that something *acts* on it. So
the tests divide in two, and the second half is the important one.

**What it does.** Stores the label with its reasoning, its confidence and the
prompt version. Labels an automatic reply from its headers for free. Keeps the
thread's own label pointing at the newest classified reply, in arrival order
rather than in whatever order the queue finished. Surfaces all of it on the
inbox API, filterable.

**What it must not do.** Stop a sequence, resume one, retire a lead, un-suppress
anybody, or take down reply ingestion when the provider is down. Those are
ADR 0020's rules and each has a test whose only purpose is that it stays true.

The eval side is tested separately here too: the labeled set covers all twelve
labels, and the confusion matrix refuses to report accuracy it did not measure.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import time as clock
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.ai.evals import all_cases, build_matrix, format_matrix, run_evals
from apps.ai.evals.cases import EvalCase
from apps.ai.evals.confusion import COSTLY_CONFUSIONS
from apps.ai.evals.reply_cases import ALL_LABELS, MIN_CASES_PER_LABEL
from apps.ai.evals.runner import CaseOutcome, EvalReport
from apps.ai.models import AIJob, AIJobStatus
from apps.ai.providers.base import AIProviderError
from apps.ai.providers.stub import ExplodingProvider, StubProvider
from apps.ai.schemas import ReplyCategory, ReplyClassification
from apps.campaigns import scheduler, services
from apps.campaigns.models import (
    ApprovalMode,
    Campaign,
    EnrollmentStatus,
    PersonalizeMode,
)
from apps.common.tenancy import tenant_context
from apps.companies import services as company_services
from apps.compliance.models import SuppressionEntry, address_hash
from apps.contacts import services as contact_services
from apps.leads.models import LeadStatus
from apps.messaging import classification
from apps.messaging import inbound as inbound_services
from apps.messaging.conversation_models import (
    NEEDS_A_HUMAN_LABELS,
    REPLY_CATEGORY_CHOICES,
    Conversation,
    InboundMessage,
)
from apps.messaging.inbound import Inbound
from apps.messaging.models import MailboxConnection, MailboxProvider, MailboxStatus

pytestmark = pytest.mark.django_db


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


@pytest.fixture(autouse=True)
def regional_policies() -> None:
    from apps.compliance.policy_seed import seed_policies

    seed_policies()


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


@pytest.fixture
def make_person(organization: Any) -> Callable[..., Any]:
    def _make(email: str) -> Any:
        with tenant_context(organization=organization):
            company, _ = company_services.upsert_company(
                organization=organization,
                source="test",
                domain=email.split("@", 1)[1],
                name="Prospect Ltd",
                country="NG",
            )
            person, _ = contact_services.upsert_person(
                organization=organization,
                company=company,
                email=email,
                source="test",
                first_name="Kwame",
                full_name="Kwame Mensah",
                country="NG",
            )
            return person

    return _make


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
def sent_message(organization: Any, mailbox: Any, make_person: Any) -> Any:
    """A real sent message, so a reply has something to thread to exactly."""
    from apps.campaigns.models import Message

    person = make_person("kwame@accraadworks.example")
    with tenant_context(organization=organization):
        campaign = Campaign.objects.create(
            organization=organization,
            name="Classification test",
            approval_mode=ApprovalMode.AUTOMATIC,
            personalize_mode=PersonalizeMode.NONE,
        )
        campaign.mailboxes.add(mailbox)
        services.add_step(campaign=campaign, subject="Your Tamale depot", body="Saw the new depot.")
        services.add_step(
            campaign=campaign, subject="Following up", body="Did this land?", delay_days=3
        )
        services.enroll(campaign=campaign, people=[person])
        when = workday()
        services.launch(campaign=campaign, now=when)
        message = Message.all_objects.get(campaign=campaign)
        scheduler.send_one(message, now=when, provider=_Provider())
        message.refresh_from_db()
        return message


def reply_to(message: Any, body: str, **overrides: Any) -> Inbound:
    defaults: dict[str, Any] = {
        "rfc_message_id": "<their-reply-1@accraadworks.example>",
        "from_address": message.to_address,
        "subject": f"Re: {message.subject}",
        "body": body,
        "in_reply_to": message.rfc_message_id,
        "received_at": timezone.now(),
        "source": "imap",
        "headers": {},
    }
    return Inbound(**(defaults | overrides))


def store(mailbox: Any, message: Any, body: str, **overrides: Any) -> Any:
    """Store one reply and run its effects, as ingestion does."""
    row, created = inbound_services.record(
        mailbox=mailbox, inbound=reply_to(message, body, **overrides)
    )
    assert created, "the fixture produced a duplicate Message-ID"
    inbound_services.apply_effects(row)
    row.refresh_from_db()
    return row


def answered(category: str, **fields: Any) -> StubProvider:
    """A stub that returns one chosen classification.

    The default stub builds a placeholder from the schema, which for an enum
    is the first member -- so every answer would be `interested` and a test
    asserting a label would be asserting the alphabet.
    """
    return StubProvider(
        responses=[
            ReplyClassification(
                category=category,
                confidence=fields.pop("confidence", "high"),
                reasoning=fields.pop("reasoning", "Because of what they wrote."),
                contains_opt_out=fields.pop("contains_opt_out", False),
                suggested_next_step=fields.pop("suggested_next_step", "Reply to them."),
            )
        ]
    )


# --------------------------------------------------------------------------- #
# The label is stored with what it rests on
# --------------------------------------------------------------------------- #


def test_a_label_is_stored_with_its_reasoning_confidence_and_prompt_version(
    mailbox: Any, sent_message: Any
) -> None:
    """A bare category is an assertion. Section 8.9 wants the rest beside it."""
    row = store(mailbox, sent_message, "Can you send more detail on the fuel tracking?")

    outcome = classification.classify_reply(row=row, provider=answered("interested"))
    row.refresh_from_db()

    assert outcome.usable
    assert row.category == "interested"
    assert row.category_confidence == "high"
    assert row.category_reasoning
    assert row.category_next_step
    assert row.classified_at is not None
    # Without the pin, a stored label cannot be attributed to the prompt that
    # produced it -- and a label outlives several prompt versions.
    assert row.category_prompt_pin.startswith("reply_classification@")
    assert "g" in row.category_prompt_pin, "the guardrails version is part of the pin"


def test_the_twelve_labels_the_prd_names_are_the_twelve_the_column_accepts() -> None:
    """One list, derived. Two lists of the same twelve strings can disagree,
    and the way they disagree is that the model returns a label the column
    will not store -- which fails at save time, after the call was paid for."""
    assert len(REPLY_CATEGORY_CHOICES) == 12
    assert {value for value, _ in REPLY_CATEGORY_CHOICES} == set(ALL_LABELS)
    assert set(ALL_LABELS) == {label.value for label in ReplyCategory}


def test_an_unlooked_at_reply_is_distinguishable_from_one_that_could_not_be_labeled(
    mailbox: Any, sent_message: Any
) -> None:
    """Blank with no timestamp is a queue that has not drained. Blank with a
    timestamp is a failure. Telling a customer the first when it is the
    second is how a stuck queue goes unnoticed for a week."""
    row = store(mailbox, sent_message, "We looked at tools like this before.")

    assert not row.is_classified
    assert not row.classification_attempted

    outcome = classification.classify_reply(row=row, provider=ExplodingProvider())
    row.refresh_from_db()

    assert not outcome.usable
    assert outcome.problems
    assert not row.is_classified
    assert row.classification_attempted, "a failed attempt must still be dated"
    assert row.classification_error


def test_a_stored_label_is_not_paid_for_twice(mailbox: Any, sent_message: Any) -> None:
    """The body of a reply does not change."""
    row = store(mailbox, sent_message, "Does this integrate with Sage?")
    classification.classify_reply(row=row, provider=answered("question"))

    provider = answered("spam")
    again = classification.classify_reply(row=row, provider=provider)
    row.refresh_from_db()

    assert not provider.calls, "the model was asked about a reply already labelled"
    assert again.decided_by == "stored"
    assert row.category == "question"


def test_force_reclassifies_against_the_current_prompt(mailbox: Any, sent_message: Any) -> None:
    row = store(mailbox, sent_message, "Not my area — Amina handles this, copied in.")
    classification.classify_reply(row=row, provider=answered("wrong_person"))

    classification.classify_reply(row=row, provider=answered("referral"), force=True)
    row.refresh_from_db()

    assert row.category == "referral"


# --------------------------------------------------------------------------- #
# Two labels are free
# --------------------------------------------------------------------------- #


def test_an_automatic_reply_is_labeled_from_its_headers_without_a_model_call(
    mailbox: Any, sent_message: Any
) -> None:
    """`detect_machine` has already read the headers. Paying a model to
    restate one is paying for a fact we have -- on the highest-volume
    message type in the product."""
    row = store(
        mailbox,
        sent_message,
        "I am out of the office until 4 March.",
        headers={"Auto-Submitted": "auto-replied"},
    )
    assert not row.is_human, "the fixture did not produce an automatic reply"

    provider = answered("interested")
    outcome = classification.classify_reply(row=row, provider=provider)
    row.refresh_from_db()

    assert not provider.calls, "a header was sent to a paid model"
    assert outcome.decided_by == "auto_reply"
    assert row.category == "out_of_office"
    assert row.category_confidence == "high"
    assert not row.category_prompt_pin, "no prompt ran, so no pin may be recorded"
    assert AIJob.objects.count() == 0


def test_a_reply_with_no_text_of_its_own_is_unclear_without_a_model_call(
    mailbox: Any, sent_message: Any
) -> None:
    """ "This is unclear" is something we are sure of, so the confidence is
    high and the call is not made."""
    row = store(mailbox, sent_message, "ok")
    row.new_text = ""
    row.save(update_fields=["new_text"])

    provider = answered("interested")
    outcome = classification.classify_reply(row=row, provider=provider)
    row.refresh_from_db()

    assert not provider.calls
    assert outcome.decided_by == "empty"
    assert row.category == "unclear"
    assert row.category_confidence == "high"


def test_the_model_sees_the_new_text_not_the_quoted_history(
    mailbox: Any, sent_message: Any
) -> None:
    """Our own footer is in every reply, and it says "to stop receiving
    these". A classifier shown the whole body reads our unsubscribe link
    back to us as the sender's request."""
    body = (
        "Sounds useful, send more.\n\n"
        "On Monday Ada wrote:\n"
        "> Saw the new depot.\n"
        "> ---\n"
        "> To stop receiving these: http://localhost:3000/unsubscribe/abc123\n"
    )
    row = store(mailbox, sent_message, body)

    provider = answered("interested")
    classification.classify_reply(row=row, provider=provider)

    sent = provider.calls[0].user_content
    assert "Sounds useful" in sent
    assert "unsubscribe/abc123" not in sent
    assert "Saw the new depot" not in sent


# --------------------------------------------------------------------------- #
# ADR 0020: a label sorts an inbox, it does not decide
# --------------------------------------------------------------------------- #


def test_not_interested_does_not_retire_the_lead(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    """A model reading "no budget this quarter" as a decline would retire
    somebody who just said when to come back, and the customer never learns
    that: a lead quietly not followed up looks exactly like one that said no."""
    from apps.leads import services as lead_services

    row = store(mailbox, sent_message, "No budget this quarter, come back after April.")
    with tenant_context(organization=organization):
        source = lead_services.get_or_create_source(organization=organization, name="test")
        lead, _ = lead_services.create_lead(
            organization=organization,
            company=row.person.company,
            source=source,
            person=row.person,
        )
    before = lead.status

    classification.classify_reply(row=row, provider=answered("not_interested"))

    lead.refresh_from_db()
    assert lead.status == before
    assert lead.status != LeadStatus.DISQUALIFIED


def test_out_of_office_does_not_resume_a_stopped_sequence(mailbox: Any, sent_message: Any) -> None:
    """Restarting outbound mail on a model's reading of one sentence is a
    machine deciding to send. ADR 0019 forbids it."""
    row = store(mailbox, sent_message, "I am away until Monday, Ifeoma is covering my inbox.")
    enrollment = sent_message.enrollment
    enrollment.refresh_from_db()
    assert enrollment.status == EnrollmentStatus.REPLIED, "the fixture did not stop the sequence"

    classification.classify_reply(row=row, provider=answered("out_of_office"))

    enrollment.refresh_from_db()
    assert enrollment.status == EnrollmentStatus.REPLIED


def test_a_label_does_not_stop_a_sequence_a_guess_had_not_stopped(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    """Only a certain match stops a sequence (ADR 0017). A label is not a
    match, and `interested` on a thread joined by a subject line must not
    cancel follow-ups somebody approved."""
    row, created = inbound_services.record(
        mailbox=mailbox,
        inbound=reply_to(
            sent_message,
            "Yes, very interested.",
            in_reply_to="",
            references="",
            rfc_message_id="<guessed@accraadworks.example>",
        ),
    )
    assert created
    inbound_services.apply_effects(row)
    row.refresh_from_db()
    assert row.replying_to is None, "the fixture threaded this exactly after all"

    enrollment = sent_message.enrollment
    enrollment.refresh_from_db()
    status_before = enrollment.status

    classification.classify_reply(row=row, provider=answered("meeting_request"))

    enrollment.refresh_from_db()
    assert enrollment.status == status_before


def test_a_dead_provider_does_not_cost_the_reply(mailbox: Any, sent_message: Any) -> None:
    """Ingestion acts on facts and never waits for a model. A reply that
    arrives while the provider is down still suppresses, still stops its
    sequence, still appears in the inbox, with the label missing."""
    row = store(mailbox, sent_message, "Please remove me from your list.")

    # The deterministic path already did its work, before any model ran.
    assert row.opt_out_detected
    assert SuppressionEntry.all_objects.filter(
        organization=mailbox.organization, value_hash=address_hash(row.from_address)
    ).exists()
    assert row.conversation is not None

    outcome = classification.classify_reply(row=row, provider=ExplodingProvider())

    assert not outcome.usable
    row.refresh_from_db()
    assert row.category == ""
    assert row.conversation is not None, "the thread survived the failure"


def test_the_classifier_cannot_lift_a_suppression(mailbox: Any, sent_message: Any) -> None:
    """The deterministic detector and the model disagree in both directions,
    and the only safe resolution is that either finding it is enough. There
    is no path here that un-suppresses, and a later model opinion must not
    soften what somebody actually asked for."""
    row = store(mailbox, sent_message, "Please remove me from your list.")
    entry = SuppressionEntry.all_objects.get(
        organization=mailbox.organization, value_hash=address_hash(row.from_address)
    )
    suppressed_at, reason = entry.suppressed_at, entry.reason

    # The model reads the same sentence as plain interest and says so.
    classification.classify_reply(row=row, provider=answered("interested", contains_opt_out=False))

    entry.refresh_from_db()
    assert entry.suppressed_at == suppressed_at
    assert entry.reason == reason
    assert SuppressionEntry.all_objects.filter(pk=entry.pk).exists()


# --------------------------------------------------------------------------- #
# The one thing it may do: add a suppression
# --------------------------------------------------------------------------- #


def test_the_model_suppresses_a_request_the_regex_did_not_match(
    mailbox: Any, sent_message: Any
) -> None:
    """The deterministic detector matches seventeen phrases. This reply
    contains none of them and is unmistakably a request to stop, which is
    the gap: a missed request is a compliance breach (section 63), and an
    invented one costs one prospect."""
    row = store(
        mailbox,
        sent_message,
        "Nothing against the product, but I would rather you did not write to me again about this.",
    )
    assert not row.opt_out_detected, "the fixture's wording is one the regex catches"

    outcome = classification.classify_reply(
        row=row, provider=answered("unsubscribe", contains_opt_out=True)
    )

    assert outcome.suppressed == row.from_address
    entry = SuppressionEntry.all_objects.get(
        organization=mailbox.organization, value_hash=address_hash(row.from_address)
    )
    # Named, so an audit can tell this from a click or a header.
    assert entry.source == "reply classifier"
    assert entry.evidence["found_by"] == "reply_classification agent"
    assert entry.evidence["model_reasoning"]
    assert entry.evidence["quote"]


def test_a_suppression_already_recorded_keeps_its_own_source(
    mailbox: Any, sent_message: Any
) -> None:
    """When `apply_effects` already suppressed on the text, re-recording it
    adds nothing and would overwrite who found it."""
    row = store(mailbox, sent_message, "Please remove me from your list.")
    entry = SuppressionEntry.all_objects.get(
        organization=mailbox.organization, value_hash=address_hash(row.from_address)
    )
    assert "reply" in entry.source

    outcome = classification.classify_reply(
        row=row, provider=answered("unsubscribe", contains_opt_out=True)
    )

    assert outcome.suppressed == "", "it suppressed something already suppressed"
    entry.refresh_from_db()
    assert entry.source != "reply classifier"


def test_a_label_that_is_not_unsubscribe_can_still_carry_an_opt_out(
    mailbox: Any, sent_message: Any
) -> None:
    """The flag is acted on independently of the category: "stop contacting
    me or I will report this" is defensibly `angry`, and the request in it
    is not a matter of opinion."""
    row = store(
        mailbox,
        sent_message,
        "This is the third email this week. Stop contacting me or I will report this as spam.",
    )

    outcome = classification.classify_reply(
        row=row, provider=answered("angry", contains_opt_out=True)
    )
    row.refresh_from_db()

    assert row.category == "angry"
    assert row.category_opt_out
    if not row.opt_out_detected:
        assert outcome.suppressed == row.from_address


# --------------------------------------------------------------------------- #
# The thread's own label
# --------------------------------------------------------------------------- #


def test_the_thread_carries_the_label_of_its_newest_classified_reply(
    mailbox: Any, sent_message: Any
) -> None:
    row = store(mailbox, sent_message, "Does this integrate with Sage?")
    classification.classify_reply(row=row, provider=answered("question"))

    conversation = Conversation.all_objects.get(pk=row.conversation_id)
    assert conversation.latest_category == "question"
    assert conversation.latest_category_at == row.received_at


def test_a_label_arriving_out_of_order_does_not_move_the_thread_backwards(
    mailbox: Any, sent_message: Any
) -> None:
    """Classification runs out of band, so a batch of replies can finish in
    any order and the last task to run is not the last reply to arrive.
    Without the arrival-time guard a thread shows whichever call the queue
    happened to finish last."""
    now = timezone.now()
    older = store(
        mailbox,
        sent_message,
        "Does this integrate with Sage?",
        rfc_message_id="<older@accraadworks.example>",
        received_at=now - timedelta(hours=2),
    )
    newer = store(
        mailbox,
        sent_message,
        "Actually, let's book a call on Tuesday.",
        rfc_message_id="<newer@accraadworks.example>",
        received_at=now,
    )

    # The newer reply finishes first, the older one second.
    classification.classify_reply(row=newer, provider=answered("meeting_request"))
    classification.classify_reply(row=older, provider=answered("question"))

    conversation = Conversation.all_objects.get(pk=newer.conversation_id)
    assert conversation.latest_category == "meeting_request"


def test_a_reply_that_matched_nobody_is_still_labeled(organization: Any, mailbox: Any) -> None:
    """A reply from an address we have no record of has no conversation. It
    is kept and shown unattached, and the label is a property of the reply
    rather than of the thread -- so it must not need one."""
    row, created = inbound_services.record(
        mailbox=mailbox,
        inbound=Inbound(
            rfc_message_id="<stranger@elsewhere.example>",
            from_address="stranger@elsewhere.example",
            subject="Partnership?",
            body="Are you open to reselling?",
            received_at=timezone.now(),
            source="imap",
        ),
    )
    assert created
    assert row.conversation is None

    outcome = classification.classify_reply(row=row, provider=answered("question"))
    row.refresh_from_db()

    assert outcome.usable
    assert row.category == "question"


# --------------------------------------------------------------------------- #
# Queueing and the sweep
# --------------------------------------------------------------------------- #


def test_classify_pending_only_picks_up_what_nobody_has_looked_at(
    mailbox: Any, sent_message: Any
) -> None:
    """The safety net under the queue: a task lost to a worker restart, or a
    reply stored before this feature existed, leaves a row with no label and
    no timestamp, and without a sweep it stays that way for ever."""
    labeled = store(
        mailbox,
        sent_message,
        "Does this integrate with Sage?",
        rfc_message_id="<a@accraadworks.example>",
    )
    classification.classify_reply(row=labeled, provider=answered("question"))

    waiting = store(
        mailbox,
        sent_message,
        "Send me the deck.",
        rfc_message_id="<b@accraadworks.example>",
        received_at=timezone.now() + timedelta(minutes=1),
    )

    totals = classification.classify_pending(organization=mailbox.organization)

    assert totals["classified"] == 1
    waiting.refresh_from_db()
    assert waiting.is_classified
    # The stub's placeholder answer is the first enum member. The point of
    # this test is which rows were picked up, not what they were called.
    assert waiting.category in {value for value, _ in REPLY_CATEGORY_CHOICES}


def test_classify_pending_is_bounded(mailbox: Any, sent_message: Any) -> None:
    """The only thing worse than an unclassified inbox is an unbounded bill."""
    for index in range(4):
        store(
            mailbox,
            sent_message,
            f"Message {index}",
            rfc_message_id=f"<bulk-{index}@accraadworks.example>",
            received_at=timezone.now() + timedelta(minutes=index),
        )

    totals = classification.classify_pending(organization=mailbox.organization, limit=2)

    assert totals["classified"] == 2
    assert InboundMessage.all_objects.filter(category="").count() == 2


def test_the_sweep_leaves_a_failed_attempt_alone_unless_asked(
    mailbox: Any, sent_message: Any
) -> None:
    """A reply the provider refuses will go on being refused, and a sweep
    that retried every failure on every pass would spend money in a loop for
    ever. The flag is for an operator who knows an outage has ended."""
    row = store(mailbox, sent_message, "Does this integrate with Sage?")
    classification.classify_reply(row=row, provider=ExplodingProvider())
    row.refresh_from_db()
    assert row.classification_attempted and not row.is_classified

    assert classification.classify_pending(organization=mailbox.organization) == {
        "classified": 0,
        "failed": 0,
        "free": 0,
        "suppressed": 0,
    }

    totals = classification.classify_pending(organization=mailbox.organization, retry_failed=True)

    assert totals["classified"] == 1
    row.refresh_from_db()
    assert row.is_classified
    assert row.classification_error == "", "the stale error outlived the success"


def test_a_two_character_decline_is_not_shortcut_to_unclear(
    mailbox: Any, sent_message: Any
) -> None:
    """ "no" is two characters and is a decline, which is a different next
    action from "we could not tell". Only a reply that cannot say anything
    skips the model."""
    row = store(mailbox, sent_message, "no")
    assert row.new_text == "no"

    provider = answered("not_interested")
    outcome = classification.classify_reply(row=row, provider=provider)

    assert provider.calls, "a real answer was shortcut to `unclear`"
    assert outcome.decided_by == "model"
    assert outcome.category == "not_interested"


def test_ingestion_asks_for_a_label_and_does_not_wait_for_one(
    mailbox: Any, sent_message: Any
) -> None:
    """A provider posting a webhook wants a 200 in a few seconds. The label
    is requested on a worker, after the commit, and ingestion reports how
    many it asked for rather than how many it got."""
    report = inbound_services.ingest(
        mailbox=mailbox,
        messages=[reply_to(sent_message, "Send more detail.")],
    )

    assert report.stored == 1
    assert report.queued == 1
    assert report.as_dict()["queued"] == 1
    # Nothing was labelled inline: the dispatch is an on_commit callback and
    # the test transaction never commits, which is exactly the production
    # guarantee being asserted -- the worker is handed a committed row or it
    # is handed nothing.
    assert InboundMessage.all_objects.filter(category="").count() == 1


def test_a_broker_that_is_down_does_not_fail_ingestion(
    monkeypatch: Any,
    django_capture_on_commit_callbacks: Any,
    mailbox: Any,
    sent_message: Any,
) -> None:
    """A reply that is stored and not queued is a reply the sweep will pick
    up. A reply that is not stored is gone."""
    from apps.messaging import tasks

    def explode(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("broker unreachable")

    monkeypatch.setattr(tasks.classify_inbound, "delay", explode)

    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        report = inbound_services.ingest(
            mailbox=mailbox, messages=[reply_to(sent_message, "Send more detail.")]
        )

    assert callbacks, "nothing was registered to run after the commit"
    assert report.stored == 1
    assert InboundMessage.all_objects.filter(category="").count() == 1


def test_the_task_labels_the_row_it_is_given(mailbox: Any, sent_message: Any) -> None:
    from apps.messaging import tasks

    row = store(mailbox, sent_message, "Send more detail.")
    result = tasks.classify_inbound(row.pk)

    assert result["category"]
    assert result["decided_by"] == "model"
    row.refresh_from_db()
    assert row.is_classified


def test_the_task_on_a_missing_row_says_so(mailbox: Any) -> None:
    from apps.messaging import tasks

    assert tasks.classify_inbound(99_999_999) == {"error": "unknown inbound message"}


# --------------------------------------------------------------------------- #
# Accounting
# --------------------------------------------------------------------------- #


def test_a_classification_is_billed_to_the_organization_that_received_it(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    row = store(mailbox, sent_message, "Does this integrate with Sage?")
    classification.classify_reply(row=row, provider=answered("question"))

    job = AIJob.objects.get(feature="reply_classification")
    assert job.organization_id == organization.pk
    assert job.status == AIJobStatus.SUCCEEDED
    assert job.subject_type == "messaging.InboundMessage"
    assert job.subject_id == str(row.public_id)
    assert job.cost_micro_usd > 0


def test_a_failed_classification_is_still_recorded_as_a_job(
    mailbox: Any, sent_message: Any
) -> None:
    """A job row that stays PENDING for ever is no failure recorded and
    nothing to alert on."""
    row = store(mailbox, sent_message, "Does this integrate with Sage?")
    classification.classify_reply(
        row=row, provider=ExplodingProvider(AIProviderError("no capacity"))
    )

    job = AIJob.objects.get(feature="reply_classification")
    assert job.status == AIJobStatus.FAILED
    assert "no capacity" in job.error_reason


def test_the_classifier_runs_on_the_cheap_tier() -> None:
    """High volume, narrow judgement, a fixed label set. One call per human
    reply on an advanced model would be a bill nobody budgeted for."""
    from apps.ai.pricing import Tier
    from apps.ai.prompts import get_prompt

    assert get_prompt("reply_classification").tier == Tier.CHEAP


# --------------------------------------------------------------------------- #
# The API
# --------------------------------------------------------------------------- #


def test_the_inbox_returns_the_label_with_its_reasoning(
    auth_client: Any, owner: Any, mailbox: Any, sent_message: Any
) -> None:
    row = store(mailbox, sent_message, "Can we book a call on Tuesday?")
    classification.classify_reply(row=row, provider=answered("meeting_request"))

    client = auth_client(owner, mailbox.organization)
    response = client.get(f"/api/v1/conversations/{row.conversation.public_id}/messages")

    assert response.status_code == 200
    body = response.json()[0]
    assert body["category"] == "meeting_request"
    assert body["category_reasoning"]
    assert body["category_confidence"] == "high"
    assert body["category_prompt_pin"].startswith("reply_classification@")
    assert body["is_classified"] is True
    assert body["needs_a_human"] is True


def test_the_inbox_can_be_filtered_to_one_label(
    auth_client: Any, owner: Any, mailbox: Any, sent_message: Any
) -> None:
    """Section 42's reason for existing: an inbox of two hundred threads is
    unusable until it can be narrowed to the ones who asked for a meeting."""
    row = store(mailbox, sent_message, "Can we book a call on Tuesday?")
    classification.classify_reply(row=row, provider=answered("meeting_request"))

    client = auth_client(owner, mailbox.organization)
    hit = client.get("/api/v1/conversations?latest_category=meeting_request")
    miss = client.get("/api/v1/conversations?latest_category=spam")

    assert hit.status_code == 200
    assert hit.json()["count"] == 1
    assert hit.json()["results"][0]["latest_category"] == "meeting_request"
    assert miss.json()["count"] == 0


def test_the_thread_view_carries_the_label_on_inbound_entries_only(
    auth_client: Any, owner: Any, mailbox: Any, sent_message: Any
) -> None:
    """A label is a reading of what somebody else wrote. Putting one on our
    own message would be marking our own homework."""
    row = store(mailbox, sent_message, "Can we book a call on Tuesday?")
    classification.classify_reply(row=row, provider=answered("meeting_request"))

    client = auth_client(owner, mailbox.organization)
    response = client.get(f"/api/v1/conversations/{row.conversation.public_id}/thread")

    assert response.status_code == 200
    entries = response.json()["thread"]
    inbound = [entry for entry in entries if entry["direction"] == "in"]
    outbound = [entry for entry in entries if entry["direction"] == "out"]
    assert inbound and inbound[0]["category"] == "meeting_request"
    assert outbound and all(entry["category"] == "" for entry in outbound)


def test_classifying_a_thread_is_a_post_because_it_costs_money(
    auth_client: Any, owner: Any, mailbox: Any, sent_message: Any
) -> None:
    row = store(mailbox, sent_message, "Can we book a call on Tuesday?")
    client = auth_client(owner, mailbox.organization)

    assert (
        client.get(f"/api/v1/conversations/{row.conversation.public_id}/classify").status_code
        == 405
    )

    response = client.post(f"/api/v1/conversations/{row.conversation.public_id}/classify")

    assert response.status_code == 200
    body = response.json()
    assert len(body["classified"]) == 1
    assert body["latest_category"]
    row.refresh_from_db()
    assert row.is_classified


def test_classifying_a_thread_skips_what_is_already_labeled(
    auth_client: Any, owner: Any, mailbox: Any, sent_message: Any
) -> None:
    row = store(mailbox, sent_message, "Can we book a call on Tuesday?")
    classification.classify_reply(row=row, provider=answered("meeting_request"))
    before = AIJob.objects.count()

    client = auth_client(owner, mailbox.organization)
    response = client.post(f"/api/v1/conversations/{row.conversation.public_id}/classify")

    assert response.status_code == 200
    assert response.json()["classified"] == []
    assert AIJob.objects.count() == before


def test_a_viewer_cannot_spend_money_on_a_label(
    auth_client: Any, make_member: Any, mailbox: Any, sent_message: Any
) -> None:
    """Re-labelling a thread is a paid model call, so it sits behind the
    write capability like the brief does -- and reading the label does not."""
    from apps.organizations.roles import Role

    row = store(mailbox, sent_message, "Can we book a call on Tuesday?")
    member = make_member(organization=mailbox.organization, role=Role.VIEWER)
    client = auth_client(member.user, mailbox.organization)

    readable = client.get(f"/api/v1/conversations/{row.conversation.public_id}/messages")
    written = client.post(f"/api/v1/conversations/{row.conversation.public_id}/classify")

    assert readable.status_code == 200, "a viewer can read the labels"
    assert written.status_code == 403


@pytest.mark.tenancy
def test_one_organization_cannot_classify_another_ones_thread(
    auth_client: Any,
    other_organization: Any,
    mailbox: Any,
    sent_message: Any,
) -> None:
    row = store(mailbox, sent_message, "Can we book a call on Tuesday?")
    client = auth_client(other_organization.created_by, other_organization)
    response = client.post(f"/api/v1/conversations/{row.conversation.public_id}/classify")

    assert response.status_code == 404
    row.refresh_from_db()
    assert not row.is_classified


# --------------------------------------------------------------------------- #
# The labeled set
# --------------------------------------------------------------------------- #


def _reply_cases() -> list[EvalCase]:
    return all_cases(prompt_name="reply_classification")


def test_every_one_of_the_twelve_labels_has_cases() -> None:
    """Four of them -- spam, angry, unclear and question -- had none before
    this phase, so nothing would have caught the prompt getting worse at
    them and the pass rate would not have moved."""
    counts = {
        label: sum(1 for case in _reply_cases() if case.gold_label == label) for label in ALL_LABELS
    }
    thin = {label: seen for label, seen in counts.items() if seen < MIN_CASES_PER_LABEL}
    assert not thin, f"labels with fewer than {MIN_CASES_PER_LABEL} cases: {thin}"


def test_every_reply_case_asserts_the_opt_out_flag_in_both_directions() -> None:
    """Missing one is a compliance breach; inventing one costs a prospect who
    asked a question about unsubscribe handling. Both are asserted
    everywhere, including where the answer is obviously false, because
    "obviously" is where a regression lands."""
    for case in _reply_cases():
        flags = [
            expectation
            for expectation in case.expectations
            if getattr(expectation, "path", "") == "contains_opt_out"
        ]
        assert len(flags) == 1, f"{case.id} does not assert contains_opt_out exactly once"
        assert isinstance(flags[0].expected, bool)


def test_an_ambiguous_reply_carries_no_gold_label() -> None:
    """Asserting either of two defensible labels is asserting a coin toss."""
    ambiguous = [case for case in _reply_cases() if not case.is_labeled]
    assert ambiguous, "no case covers a reply with two defensible readings"
    for case in ambiguous:
        assert not any(
            getattr(expectation, "path", "") == "category" for expectation in case.expectations
        ), f"{case.id} has no gold label but asserts a category anyway"


def test_the_costly_confusions_name_labels_that_exist() -> None:
    """A typo in this table would silently stop reporting the confusion it
    was written to catch."""
    for gold, predicted, cost in COSTLY_CONFUSIONS:
        assert gold in ALL_LABELS, gold
        assert predicted in ALL_LABELS, predicted
        assert gold != predicted
        assert cost


# --------------------------------------------------------------------------- #
# The confusion matrix
# --------------------------------------------------------------------------- #


def outcome(gold: str, predicted: str | None, *, case_id: str = "") -> CaseOutcome:
    """One scored case, built here rather than taken from a real run.

    The registered eval cases are module-level singletons shared by every
    test in the session. An earlier draft of these tests ran the real set and
    then rewrote ``gold_label`` on the outcomes' cases to script a matrix --
    which corrupted the committed set for every test that ran afterwards, and
    the failure surfaced in a later test that had nothing to do with it.
    Building the outcomes is both isolated and clearer about what is asserted.
    """
    return CaseOutcome(
        case=EvalCase(
            id=case_id or f"synthetic/{gold or 'ambiguous'}->{predicted}",
            prompt_name="reply_classification",
            user_content="whatever they wrote",
            gold_label=gold,
        ),
        passed=gold == predicted,
        output=(
            None
            if predicted is None
            else ReplyClassification(category=predicted, confidence="high")
        ),
    )


def scored(*pairs: tuple[str, str | None], provider: str = "anthropic") -> EvalReport:
    report = EvalReport(provider=provider, model_id="test-model")
    report.outcomes = [outcome(gold, predicted) for gold, predicted in pairs]
    return report


def test_the_matrix_counts_what_it_was_given() -> None:
    """Scored against predictions the test chose, so the arithmetic is
    checkable without a model."""
    report = scored(
        ("interested", "interested"),
        ("objection", "not_interested"),
        ("unsubscribe", "unsubscribe"),
        ("", "spam"),
    )

    matrix = build_matrix(report, labels=ALL_LABELS)

    assert matrix.scored == 3
    assert matrix.correct == 2
    assert matrix.accuracy == pytest.approx(2 / 3)
    assert matrix.excluded == [report.outcomes[3].case.id]
    assert matrix.count("objection", "not_interested") == 1
    assert matrix.count("objection", "objection") == 0
    # The confusion that retires a prospect who has just explained how to win
    # them, named with its cost rather than left in the grid to be found.
    assert [(gold, predicted, seen) for gold, predicted, seen, _ in matrix.costly()] == [
        ("objection", "not_interested", 1)
    ]


def test_a_label_nothing_predicted_has_undefined_precision_not_zero() -> None:
    """Printing 0% would read as "it never gets this right" when it means
    "it never guessed this" (ADR 0009)."""
    matrix = build_matrix(scored(("interested", "interested")), labels=ALL_LABELS)

    assert matrix.score("interested").precision == 1.0
    assert matrix.score("spam").precision is None
    assert matrix.score("spam").recall is None
    assert matrix.score("spam").support == 0
    assert "spam" in matrix.unmeasured_labels()
    assert len(matrix.unmeasured_labels()) == 11


def test_a_matrix_over_no_labeled_cases_has_no_accuracy_rather_than_zero() -> None:
    matrix = build_matrix(scored(("", "spam"), ("", "angry")), labels=ALL_LABELS)

    assert matrix.scored == 0
    assert matrix.accuracy is None
    assert not matrix.measures_accuracy
    assert len(matrix.excluded) == 2


def test_a_provider_error_is_counted_as_an_error_not_as_a_wrong_answer() -> None:
    """A refusal and a wrong label call for different work."""
    matrix = build_matrix(scored(("interested", None), ("interested", "spam")), labels=ALL_LABELS)

    assert len(matrix.errored) == 1
    assert matrix.scored == 1
    assert matrix.count("interested", "spam") == 1
    assert matrix.score("interested").recall == 0.0


def test_a_measured_matrix_reports_its_numbers() -> None:
    """The counterpart to the stub test below: when a real provider answered,
    the accuracy, the per-label table and the costly confusions are all
    printed. Withholding them would be the opposite failure."""
    rendered = format_matrix(
        build_matrix(
            scored(
                ("interested", "interested"),
                ("objection", "not_interested"),
                ("unsubscribe", "interested"),
            ),
            labels=ALL_LABELS,
        )
    )

    assert "Accuracy: 1/3 (33%)" in rendered
    assert "precision" in rendered
    assert "Confusions with a product cost" in rendered
    assert "continues a sequence after a request to stop" in rendered
    assert "ACCURACY NOT MEASURED" not in rendered


def test_the_matrix_refuses_to_report_accuracy_against_the_stub() -> None:
    """The stub builds a placeholder from the schema, which for an enum is
    the first member -- so it answers `interested` to every case and its
    accuracy is 9%. Printing that would be reporting a measurement nobody
    took (section 8.9)."""
    report = run_evals(prompt_name="reply_classification", provider=StubProvider())
    matrix = build_matrix(report, labels=ALL_LABELS)
    rendered = format_matrix(matrix)

    assert matrix.scored > 0, "the committed set produced no predictions at all"
    assert matrix.provider == "stub"
    assert not matrix.measures_accuracy
    assert "ACCURACY NOT MEASURED" in rendered
    assert "Accuracy:" not in rendered, "a number was printed anyway"
    # Not one percentage anywhere in the report. Recall and precision are
    # withheld rather than printed as the zeros they would be: a column of
    # 0% under that banner is the exact contradiction the module exists to
    # avoid, and "%" is what a reader skimming for a number finds.
    assert "%" not in rendered
    assert "not measured" in rendered
    # The costly-confusion report is a serious claim about the prompt, and
    # against a placeholder it is not true.
    assert "Confusions with a product cost" not in rendered
    assert "Largest off-diagonal cells" not in rendered


def test_the_matrix_lists_every_label_even_when_the_run_produced_none() -> None:
    """A label absent from the grid is a label nobody can see is missing."""
    matrix = build_matrix(scored(("interested", "interested")), labels=ALL_LABELS)
    rendered = format_matrix(matrix)

    assert matrix.labels == ALL_LABELS
    for label in ALL_LABELS:
        assert label in rendered


def test_the_committed_set_still_runs_end_to_end() -> None:
    """The one test that puts the real cases through the real runner, so a
    broken fixture is caught. It asserts coverage and cost, not accuracy --
    the stub has no opinion."""
    report = run_evals(prompt_name="reply_classification", provider=StubProvider())

    assert report.total == len(all_cases(prompt_name="reply_classification"))
    assert report.cost_micro_usd > 0
    assert "classification" in report.by_tag()
    assert "compliance" in report.by_tag()
    assert all(item.output is not None for item in report.outcomes)


def test_needs_a_human_covers_the_labels_a_person_must_see() -> None:
    """Advisory and read by the inbox only. `not_interested` is deliberately
    absent from the no-action set instead -- a decline is a sales fact
    somebody may want to argue with."""
    from apps.messaging.conversation_models import NO_ACTION_LABELS

    assert "angry" in NEEDS_A_HUMAN_LABELS
    assert "meeting_request" in NEEDS_A_HUMAN_LABELS
    assert "objection" in NEEDS_A_HUMAN_LABELS
    assert "not_interested" not in NO_ACTION_LABELS
    assert "unclear" not in NO_ACTION_LABELS
    assert NEEDS_A_HUMAN_LABELS.isdisjoint(NO_ACTION_LABELS)
