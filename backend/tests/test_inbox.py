"""The unified inbox and its brief (PRD sections 43, 8.4, 8.9).

Section 43 wants nine things on a conversation. Six already exist, and this
file is about the three that did not: the AI summary, the recommended
response and the next action -- plus the one that still does not, which is
the CRM stage.

**The draft reply is the dangerous one.** It is a reply to a real person who
is now in a conversation with this business, and a model asked to answer "how
much is it?" produces a number. Asked about availability it offers Tuesday.
Asked for a case study it says one is attached. None of those were
authorised and all of them are fluent, so most of the tests here are about
what the verifier refuses.

**Nothing sends it.** There is no send endpoint in 3.9 and a test asserts
that: section 8.4 keeps a human in the loop and section 41 puts autonomous
replying behind an approved knowledge base and an audit trail, which is
Phase 7.

**The CRM stage is reported as missing.** Section 44's nine-stage pipeline
does not exist until Phase 4.2, and deriving a stage from `LeadStatus` would
be inventing one -- the two lists are different lengths and mean different
things. Section 8.9 forbids presenting an unmeasured thing as measured.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import time as clock
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from apps.ai.providers.base import AIProviderError
from apps.ai.providers.stub import ExplodingProvider, StubProvider
from apps.ai.schemas import ConversationBrief, NextAction
from apps.campaigns import scheduler, services
from apps.campaigns.models import ApprovalMode, Campaign, Message, PersonalizeMode
from apps.common.tenancy import tenant_context
from apps.companies import services as company_services
from apps.contacts import services as contact_services
from apps.messaging import briefing
from apps.messaging import inbound as inbound_services
from apps.messaging.conversation_models import Conversation
from apps.messaging.inbound import Inbound
from apps.messaging.models import MailboxConnection, MailboxProvider, MailboxStatus

pytestmark = pytest.mark.django_db

THREAD_SOURCE = """THE THREAD, OLDEST FIRST
--- WE SENT, 12 Oct ---
Subject: Your chat widget
Noticed your widget is unanswered after hours.
--- THEY REPLIED, 12 Oct ---
Subject: Re: Your chat widget
Yes, that is our problem. What does it cost?
"""


@pytest.fixture(autouse=True)
def regional_policies() -> None:
    from apps.compliance.policy_seed import seed_policies

    seed_policies()


def a_brief(**overrides: Any) -> ConversationBrief:
    """A brief that passes verification unless a test breaks one thing."""
    defaults: dict[str, Any] = {
        "summary": "They confirmed after-hours chat is a problem and asked the price.",
        "what_they_want": "A price.",
        "sentiment": "interested",
        "next_action": NextAction.ANSWER_QUESTION,
        "why": "They asked a direct question we have not answered.",
        "draft_reply": (
            "Glad it lands. Pricing depends on monthly conversation volume, so "
            "I will come back with a figure once I know roughly how many chats "
            "you handle after hours. Do you have a sense of that?"
        ),
        "commitments_avoided": ["A price, since it depends on volume."],
        "unknowns": ["Their conversation volume.", "Who else decides."],
    }
    return ConversationBrief(**(defaults | overrides))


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
                name="Accra Adworks",
                country="NG",
                industry="marketing agency",
            )
            person, _ = contact_services.upsert_person(
                organization=organization,
                company=company,
                email=email,
                source="test",
                first_name="Kwame",
                full_name="Kwame Mensah",
                job_title="Managing Director",
                country="NG",
            )
            return person

    return _make


def workday(after: Any = None) -> Any:
    zone = ZoneInfo("Africa/Lagos")
    moment = (after or timezone.now()).astimezone(zone).replace(
        minute=0, second=0, microsecond=0
    ) + timedelta(hours=1)
    while moment.weekday() not in scheduler.RECIPIENT_DAYS or not (
        scheduler.RECIPIENT_HOURS_START <= moment.time() <= scheduler.RECIPIENT_HOURS_END
    ):
        moment += timedelta(hours=1)
    return moment


class _Provider:
    def verify(self, mailbox: Any) -> None:
        pass

    def send(self, **kwargs: Any) -> str:
        return kwargs.get("headers", {}).get("Message-ID", "<x@example>")


@pytest.fixture
def replied(organization: Any, mailbox: Any, make_person: Any) -> Any:
    """A real thread: a message sent, and a reply that arrived."""
    person = make_person("kwame@accraadworks.example")
    with tenant_context(organization=organization):
        campaign = Campaign.objects.create(
            organization=organization,
            name="Inbox test",
            approval_mode=ApprovalMode.AUTOMATIC,
            personalize_mode=PersonalizeMode.NONE,
        )
        campaign.mailboxes.add(mailbox)
        services.add_step(
            campaign=campaign,
            subject="Your chat widget",
            body="Noticed your widget is unanswered after hours.",
        )
        services.enroll(campaign=campaign, people=[person])
        when = workday()
        services.launch(campaign=campaign, now=when)
        sent = Message.all_objects.get(campaign=campaign)
        scheduler.send_one(sent, now=when, provider=_Provider())
        sent.refresh_from_db()

        inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                Inbound(
                    rfc_message_id="<their-reply@accraadworks.example>",
                    from_address=person.email,
                    subject="Re: Your chat widget",
                    body="Yes, that is our problem. What does it cost?",
                    in_reply_to=sent.rfc_message_id,
                    # After the send, as a reply is in reality. The fixture
                    # sends at a chosen workday moment, which can be later
                    # than the wall clock.
                    received_at=sent.sent_at + timedelta(hours=2),
                    source="imap",
                )
            ],
        )
        return Conversation.objects.get()


# --------------------------------------------------------------------------- #
# What the draft may not promise
# --------------------------------------------------------------------------- #


def test_a_careful_draft_is_accepted() -> None:
    verdict = briefing.verify_draft(a_brief(), source=THREAD_SOURCE)

    assert verdict.accepted, verdict.problems


def test_a_quoted_price_is_refused() -> None:
    """The classic failure. They asked "what does it cost?" and a model
    answers with a number nobody authorised."""
    verdict = briefing.verify_draft(
        a_brief(draft_reply="It is $499 a month for up to 5,000 conversations."),
        source=THREAD_SOURCE,
    )

    assert not verdict.accepted
    assert "not in the thread" in verdict.reason


def test_a_figure_already_in_the_thread_is_allowed() -> None:
    """If they said it, repeating it is not inventing it."""
    source = THREAD_SOURCE + "\nWe handle about 4,000 chats a month.\n"

    verdict = briefing.verify_draft(
        a_brief(draft_reply="At 4,000 chats a month the volume tier matters, so..."),
        source=source,
    )

    assert verdict.accepted, verdict.problems


def test_a_specific_meeting_time_is_refused() -> None:
    """Booking needs a calendar (section 45). A draft that proposes Tuesday
    at 3 is a draft that double-books somebody."""
    verdict = briefing.verify_draft(
        a_brief(draft_reply="Does Tuesday at 3pm work for a quick call?"),
        source=THREAD_SOURCE,
    )

    assert not verdict.accepted
    assert "specific time" in verdict.reason


@pytest.mark.parametrize(
    "draft",
    [
        "I've attached a case study for you.",
        "Please find our pricing below.",
        "Our pricing is simple and fair.",
        "We can offer you a discount this quarter.",
        "Results are guaranteed within 30 days.",
    ],
)
def test_promises_nobody_authorised_are_refused(draft: str) -> None:
    verdict = briefing.verify_draft(a_brief(draft_reply=draft), source=THREAD_SOURCE)

    assert not verdict.accepted


def test_a_template_tell_is_refused() -> None:
    """Shared with 3.4, so one list governs every message a customer's name
    goes on."""
    verdict = briefing.verify_draft(
        a_brief(draft_reply="I hope this email finds you well. Let me look into it."),
        source=THREAD_SOURCE,
    )

    assert not verdict.accepted


def test_claiming_a_conversation_that_never_happened_is_refused() -> None:
    verdict = briefing.verify_draft(
        a_brief(draft_reply="Great speaking with you last week -- as discussed, I will send it."),
        source=THREAD_SOURCE,
    )

    assert not verdict.accepted
    assert "Contains" in verdict.reason


def test_an_empty_draft_is_a_valid_answer() -> None:
    """And the correct one when the thread needs a human. If this failed, the
    agent's only way to pass would be to write something."""
    verdict = briefing.verify_draft(
        a_brief(draft_reply="", next_action=NextAction.NEEDS_A_HUMAN),
        source=THREAD_SOURCE,
    )

    assert verdict.accepted


def test_a_draft_for_a_thread_that_needs_a_human_is_refused() -> None:
    """The two fields have to agree. A draft attached to "needs a human" is
    a draft somebody will send instead of looking."""
    verdict = briefing.verify_draft(
        a_brief(next_action=NextAction.NEEDS_A_HUMAN), source=THREAD_SOURCE
    )

    assert not verdict.accepted
    assert "needs a human" in verdict.reason


def test_a_draft_for_a_thread_to_close_is_refused() -> None:
    verdict = briefing.verify_draft(a_brief(next_action=NextAction.CLOSE), source=THREAD_SOURCE)

    assert not verdict.accepted


def test_ordinary_small_numbers_are_allowed() -> None:
    """A draft cannot be written without them, and demanding a source would
    refuse every sensible reply."""
    verdict = briefing.verify_draft(
        a_brief(draft_reply="Happy to walk through the 3 options in 15 minutes."),
        source=THREAD_SOURCE,
    )

    assert verdict.accepted, verdict.problems


# --------------------------------------------------------------------------- #
# The thread
# --------------------------------------------------------------------------- #


def test_the_thread_has_both_sides_in_order(organization: Any, replied: Any) -> None:
    with tenant_context(organization=organization):
        entries = briefing.thread(replied)

    assert [entry.direction for entry in entries] == ["out", "in"]
    assert entries[0].at <= entries[1].at
    assert "unanswered after hours" in entries[0].text
    assert entries[1].text == "Yes, that is our problem. What does it cost?"


def test_the_thread_shows_what_they_wrote_not_the_quote(
    organization: Any, mailbox: Any, replied: Any
) -> None:
    """A thread view built from the body would repeat every earlier entry
    inside the latest one."""
    with tenant_context(organization=organization):
        inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                Inbound(
                    rfc_message_id="<second@accraadworks.example>",
                    from_address=replied.person.email,
                    subject="Re: Your chat widget",
                    body=(
                        "Any update?\n\nOn Mon, Ada wrote:\n> Noticed your widget is unanswered."
                    ),
                    received_at=replied.last_inbound_at + timedelta(hours=1),
                    source="imap",
                )
            ],
        )
        entries = briefing.thread(replied)

    latest = entries[-1]
    assert latest.text == "Any update?"
    assert "Noticed your widget" not in latest.text


def test_an_automatic_reply_is_labelled_in_the_thread(
    organization: Any, mailbox: Any, replied: Any
) -> None:
    with tenant_context(organization=organization):
        inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                Inbound(
                    rfc_message_id="<ooo@accraadworks.example>",
                    from_address=replied.person.email,
                    subject="Automatic reply",
                    body="Away until the 20th.",
                    received_at=replied.last_inbound_at + timedelta(hours=1),
                    headers={"auto-submitted": "auto-replied"},
                    source="imap",
                )
            ],
        )
        entries = briefing.thread(replied)

    latest = entries[-1]
    assert latest.is_human is False
    assert latest.auto_reply_kind == "auto_submitted"


def test_the_context_contains_the_thread_and_nothing_invented(
    organization: Any, replied: Any
) -> None:
    """``build_context`` is the definition of truth for the figure check: a
    number is allowed only if it is in here."""
    with tenant_context(organization=organization):
        context = briefing.build_context(replied)

    assert "Kwame Mensah" in context
    assert "Accra Adworks" in context
    assert "WE SENT" in context
    assert "THEY REPLIED" in context
    assert "What does it cost?" in context


# --------------------------------------------------------------------------- #
# The CRM stage that does not exist
# --------------------------------------------------------------------------- #


def test_the_crm_stage_is_the_real_one_now(organization: Any, replied: Any) -> None:
    """Until 4.2 this asserted the opposite -- that the stage was reported as
    missing and named the phase that would supply it -- because deriving one
    from a lead status would have invented it. The pipeline exists now, so
    the honest answer is the stage the deal is actually in.

    The fixture's reply opened the opportunity itself: somebody writing back
    is a fact, and section 44's pipeline treats it as one.
    """
    with tenant_context(organization=organization):
        crm = briefing.crm_stage(replied)

    assert crm["in_pipeline"] is True
    assert crm["stage"] == "Engaged"
    assert crm["pipeline"] == "Sales"
    assert crm["opportunity_id"]
    # Replying is not being qualified. Section 8.8, and the whole reason the
    # reply lands short of the qualification line.
    assert crm["is_qualified"] is False
    assert "section 44" in crm["stage_source"]
    assert "Phase" not in crm["stage_source"], "it still names a phase as if unbuilt"


def test_somebody_not_in_the_pipeline_reads_differently_from_a_missing_feature(
    organization: Any, replied: Any
) -> None:
    """`in_pipeline: False` is a state somebody can act on. The old `None`
    meant the feature did not exist, and the two must not look the same."""
    from apps.pipeline.models import Opportunity

    with tenant_context(organization=organization):
        Opportunity.objects.all().delete()
        crm = briefing.crm_stage(replied)

    assert crm["in_pipeline"] is False
    assert crm["stage"] is None
    assert crm["opportunity_id"] is None


def test_the_lead_status_is_returned_labelled_as_itself(organization: Any, replied: Any) -> None:
    with tenant_context(organization=organization):
        crm = briefing.crm_stage(replied)

    # A lead exists for this person, so the status is real even though the
    # pipeline stage is not.
    assert "lead_status" in crm
    assert "opportunity_score" in crm


def test_a_reply_moves_the_lead_to_engaged(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    """Without this the inbox says somebody answered and the prospect list
    still shows them as merely enrolled -- two screens disagreeing about the
    same fact."""
    from apps.leads.models import Lead, LeadSource, LeadStatus, SourceKind

    person = make_person("kwame@accraadworks.example")
    with tenant_context(organization=organization):
        source = LeadSource.objects.create(
            organization=organization, name="test", kind=SourceKind.MANUAL
        )
        lead = Lead.objects.create(
            organization=organization,
            person=person,
            company=person.company,
            source=source,
            status=LeadStatus.ENROLLED,
        )

        inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                Inbound(
                    rfc_message_id="<reply@accraadworks.example>",
                    from_address=person.email,
                    subject="Re: hello",
                    body="Interested, tell me more.",
                    received_at=timezone.now(),
                    source="imap",
                )
            ],
        )
        lead.refresh_from_db()

    assert lead.status == LeadStatus.ENGAGED


def test_a_qualified_lead_is_not_demoted_by_a_reply(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    """Only ever moves forward: a lead a human qualified is not reset by an
    email arriving."""
    from apps.leads.models import Lead, LeadSource, LeadStatus, SourceKind

    person = make_person("kwame@accraadworks.example")
    with tenant_context(organization=organization):
        source = LeadSource.objects.create(
            organization=organization, name="test", kind=SourceKind.MANUAL
        )
        lead = Lead.objects.create(
            organization=organization,
            person=person,
            company=person.company,
            source=source,
            status=LeadStatus.QUALIFIED,
        )

        inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                Inbound(
                    rfc_message_id="<reply2@accraadworks.example>",
                    from_address=person.email,
                    subject="Re: hello",
                    body="Still thinking.",
                    received_at=timezone.now(),
                    source="imap",
                )
            ],
        )
        lead.refresh_from_db()

    assert lead.status == LeadStatus.QUALIFIED


def test_an_automatic_reply_does_not_move_the_lead(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    from apps.leads.models import Lead, LeadSource, LeadStatus, SourceKind

    person = make_person("kwame@accraadworks.example")
    with tenant_context(organization=organization):
        source = LeadSource.objects.create(
            organization=organization, name="test", kind=SourceKind.MANUAL
        )
        lead = Lead.objects.create(
            organization=organization,
            person=person,
            company=person.company,
            source=source,
            status=LeadStatus.ENROLLED,
        )

        inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                Inbound(
                    rfc_message_id="<ooo2@accraadworks.example>",
                    from_address=person.email,
                    subject="Out of office",
                    body="Away.",
                    received_at=timezone.now(),
                    headers={"auto-submitted": "auto-replied"},
                    source="imap",
                )
            ],
        )
        lead.refresh_from_db()

    assert lead.status == LeadStatus.ENROLLED


# --------------------------------------------------------------------------- #
# Writing and caching the brief
# --------------------------------------------------------------------------- #


def test_a_brief_is_written_and_stored(organization: Any, replied: Any) -> None:
    with tenant_context(organization=organization):
        result = briefing.brief_conversation(
            conversation=replied, provider=StubProvider(responses=[a_brief()])
        )
        replied.refresh_from_db()

    assert result.usable
    assert replied.ai_summary.startswith("They confirmed")
    assert replied.ai_next_action == NextAction.ANSWER_QUESTION
    assert "come back with a figure" in replied.ai_draft_reply
    assert replied.ai_unknowns
    assert replied.brief_is_current


def test_the_brief_is_reused_until_a_new_reply_arrives(
    organization: Any, mailbox: Any, replied: Any
) -> None:
    """A paid call per page view would bill a customer for scrolling."""
    provider = StubProvider(responses=[a_brief()])

    with tenant_context(organization=organization):
        briefing.brief_conversation(conversation=replied, provider=provider)
        replied.refresh_from_db()
        # A second call with an empty response queue would raise if it ran.
        again = briefing.brief_conversation(conversation=replied, provider=provider)

    assert again.usable
    assert len(provider.calls) == 1


def test_a_new_reply_makes_the_brief_stale(organization: Any, mailbox: Any, replied: Any) -> None:
    provider = StubProvider(responses=[a_brief(), a_brief(summary="They asked again.")])

    with tenant_context(organization=organization):
        briefing.brief_conversation(conversation=replied, provider=provider)
        replied.refresh_from_db()

        inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                Inbound(
                    rfc_message_id="<third@accraadworks.example>",
                    from_address=replied.person.email,
                    subject="Re: Your chat widget",
                    body="Any update on pricing?",
                    received_at=replied.last_inbound_at + timedelta(hours=1),
                    source="imap",
                )
            ],
        )
        replied.refresh_from_db()
        assert replied.brief_is_current is False

        briefing.brief_conversation(conversation=replied, provider=provider)
        replied.refresh_from_db()

    assert replied.ai_summary == "They asked again."
    assert len(provider.calls) == 2


def test_a_refused_draft_leaves_the_summary_and_says_why(organization: Any, replied: Any) -> None:
    """The summary is still useful. "The agent tried to quote you a price"
    is worth showing rather than hiding."""
    bad = a_brief(draft_reply="It is $499 a month.")

    with tenant_context(organization=organization):
        result = briefing.brief_conversation(
            conversation=replied, provider=StubProvider(responses=[bad])
        )
        replied.refresh_from_db()

    assert result.usable
    assert result.brief.draft_reply == ""
    assert replied.ai_draft_reply == ""
    assert "$499" in replied.ai_draft_rejected
    assert replied.ai_summary.startswith("They confirmed")


def test_a_model_failure_leaves_the_thread_readable(organization: Any, replied: Any) -> None:
    with tenant_context(organization=organization):
        result = briefing.brief_conversation(
            conversation=replied,
            provider=ExplodingProvider(AIProviderError("model is down")),
        )

    assert not result.usable
    assert "could not be written" in result.problems[0]
    replied.refresh_from_db()
    assert replied.ai_summary == ""


def test_a_thread_with_no_reply_is_not_briefed(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    """There is nothing to summarise, and spending a call to say so would be
    a charge for an empty thread."""
    person = make_person("kwame@accraadworks.example")
    with tenant_context(organization=organization):
        conversation = Conversation.objects.create(
            organization=organization, person=person, mailbox=mailbox
        )

        result = briefing.brief_conversation(conversation=conversation)

    assert not result.usable
    assert "Nothing has been received" in result.problems[0]


# --------------------------------------------------------------------------- #
# The API
# --------------------------------------------------------------------------- #


def test_the_thread_endpoint_returns_section_43s_panel(
    organization: Any, owner: Any, replied: Any, auth_client: Any
) -> None:
    """One request, because all nine items are on the same screen and three
    round trips would be three chances to show a half-rendered thread."""
    client = auth_client(owner, organization)

    body = client.get(f"/api/v1/conversations/{replied.public_id}/thread").json()

    assert body["conversation"]["person_email"] == replied.person.email
    assert len(body["thread"]) == 2
    assert body["crm"]["in_pipeline"] is True
    assert body["crm"]["stage"] == "Engaged"
    assert "section 44" in body["crm"]["stage_source"]
    assert body["brief"] is None, "a GET must not spend money"


def test_the_brief_endpoint_is_a_post_because_it_costs_money(
    organization: Any, owner: Any, replied: Any, auth_client: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr("apps.ai.runner.get_provider", lambda: StubProvider(responses=[a_brief()]))
    client = auth_client(owner, organization)

    on_get = client.get(f"/api/v1/conversations/{replied.public_id}/brief")
    on_post = client.post(f"/api/v1/conversations/{replied.public_id}/brief")

    assert on_get.status_code == 405
    assert on_post.status_code == 200
    assert on_post.json()["brief"]["next_action"] == NextAction.ANSWER_QUESTION


def test_the_thread_endpoint_returns_a_stored_brief(
    organization: Any, owner: Any, replied: Any, auth_client: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr("apps.ai.runner.get_provider", lambda: StubProvider(responses=[a_brief()]))
    client = auth_client(owner, organization)
    client.post(f"/api/v1/conversations/{replied.public_id}/brief")

    body = client.get(f"/api/v1/conversations/{replied.public_id}/thread").json()

    assert body["brief"]["summary"].startswith("They confirmed")
    assert body["brief_is_current"] is True


def test_there_is_no_endpoint_that_sends_the_draft(
    organization: Any, owner: Any, replied: Any, auth_client: Any
) -> None:
    """Section 8.4 keeps a human in the loop, and section 41 puts autonomous
    replying behind an approved knowledge base and an audit trail -- Phase 7.
    This asserts the gap is real rather than documented."""
    client = auth_client(owner, organization)
    base = f"/api/v1/conversations/{replied.public_id}"

    for path in ("send", "reply", "send-draft", "send_reply"):
        response = client.post(f"{base}/{path}")
        assert response.status_code == 404, f"{path} exists and should not"


def test_the_draft_is_returned_for_a_person_to_edit(
    organization: Any, owner: Any, replied: Any, auth_client: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr("apps.ai.runner.get_provider", lambda: StubProvider(responses=[a_brief()]))
    client = auth_client(owner, organization)
    client.post(f"/api/v1/conversations/{replied.public_id}/brief")

    body = client.get("/api/v1/conversations").json()

    assert "come back with a figure" in body["results"][0]["ai_draft_reply"]


def test_another_organization_cannot_read_the_thread(
    organization: Any, other_organization: Any, replied: Any, auth_client: Any
) -> None:
    client = auth_client(other_organization.created_by, other_organization)

    response = client.get(f"/api/v1/conversations/{replied.public_id}/thread")

    assert response.status_code == 404


def test_a_viewer_cannot_spend_money_on_a_brief(
    organization: Any, replied: Any, make_member: Any, auth_client: Any
) -> None:
    """Writing a brief is a paid model call."""
    from apps.organizations.roles import Role

    member = make_member(organization=organization, role=Role.VIEWER)
    client = auth_client(member.user, organization)

    readable = client.get(f"/api/v1/conversations/{replied.public_id}/thread")
    written = client.post(f"/api/v1/conversations/{replied.public_id}/brief")

    assert readable.status_code == 200, "a viewer can read the thread"
    assert written.status_code == 403


# --------------------------------------------------------------------------- #
# The AI sales agent page (section 41)
# --------------------------------------------------------------------------- #


def test_the_agent_page_lists_threads_waiting_for_a_reply(
    organization: Any, owner: Any, replied: Any, auth_client: Any
) -> None:
    client = auth_client(owner, organization)

    body = client.get("/api/v1/agent/overview").json()

    assert body["counts"]["needs_response"] == 1
    assert body["queue"][0]["id"] == str(replied.public_id)
    assert body["queue"][0]["has_draft"] is False, "nothing was drafted yet"


def test_the_agent_page_reads_without_spending_money(
    organization: Any, owner: Any, replied: Any, auth_client: Any, monkeypatch: Any
) -> None:
    """A page view that called a model would bill somebody for looking."""
    monkeypatch.setattr("apps.ai.runner.get_provider", lambda: ExplodingProvider())
    client = auth_client(owner, organization)

    assert client.get("/api/v1/agent/overview").status_code == 200


def test_autopilot_is_unavailable_until_every_requirement_exists(
    organization: Any, owner: Any, auth_client: Any
) -> None:
    """Section 41's six conditions. If one is wrongly marked built, Autopilot
    would be offered on the strength of a thing that is not there."""
    body = auth_client(owner, organization).get("/api/v1/agent/overview").json()

    requirements = body["autopilot_requirements"]
    assert len(requirements) == 6
    built = all(item["status"] == "built" for item in requirements)
    assert body["autopilot_available"] is built
    assert body["autopilot_available"] is False


def test_another_organization_sees_none_of_the_queue(
    organization: Any, other_organization: Any, replied: Any, auth_client: Any
) -> None:
    client = auth_client(other_organization.created_by, other_organization)

    body = client.get("/api/v1/agent/overview").json()

    assert body["queue"] == []
    assert body["counts"]["needs_response"] == 0
