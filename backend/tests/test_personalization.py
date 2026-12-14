"""Writing a message for one person (PRD sections 38, 8.9).

This is the riskiest output in the product. Everything else an agent produces
is shown to the customer, who can disbelieve it. This is sent to a stranger
under the customer's name, four hundred times, and nobody reads all four
hundred.

So most of these tests are about what the verifier **refuses**. The ones that
matter, in order of how badly the failure lands on a real person:

**An invented supporting quote.** The one failure that defeats every other
safeguard: a model that fabricates its own evidence has made the grounding
check agree with it. A single fabricated quote must reject the whole message.

**An unsupported opening.** The opening is the only field allowed to assert
anything about the recipient, so an ungrounded one is exactly the sentence
that must not be sent.

**An invented number.** "You grew 40% last year" is the classic
hallucination, and a figure is cheap to check.

**A claimed relationship.** "Great speaking with you last week" to someone
you have never met is a lie the recipient can disprove, and it is worse than
a generic email.

Everything rejected falls back to the template, which a human wrote. A
campaign that halts over one bad sentence is worse than one that sends the
copy its owner authored -- so the tests also check that the fallback happens
quietly and is recorded.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from apps.ai.providers.base import AIProviderError
from apps.ai.providers.stub import ExplodingProvider, StubProvider
from apps.ai.schemas import Confidence, Evidence, PersonalizedMessage
from apps.campaigns import personalization, scheduler, services
from apps.campaigns.models import (
    ApprovalMode,
    Campaign,
    Message,
    Offer,
    PersonalizeMode,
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


MATERIAL = """PROSPECT
Company: Accra Adworks
Industry: marketing agency
Country: GH

RECIPIENT
Name: Kwame Mensah
Job title: Managing Director

VERIFIED RESEARCH
Observation: hiring two paid media buyers in Accra
Implication: campaign reporting is about to be stretched across more accounts
Evidence quote: "We are hiring two paid media buyers to join our Accra team"
Personalization point: expanding the paid media team
Supporting quote: "join our Accra team this quarter"
"""


def message(**overrides: Any) -> PersonalizedMessage:
    """A message that passes, unless a test breaks one thing about it."""
    defaults: dict[str, Any] = {
        "subject": "two new media buyers",
        "opening": "Saw you're hiring two paid media buyers for the Accra team.",
        "body": "We build reporting that keeps per-account margin visible as a team grows.",
        "call_to_action": "Is reporting something you do by hand today?",
        "grounded_in": [
            Evidence(
                claim="They are hiring two paid media buyers.",
                source_type="careers_page",
                quote="We are hiring two paid media buyers to join our Accra team",
                confidence=Confidence.HIGH,
            )
        ],
    }
    return PersonalizedMessage(**(defaults | overrides))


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
        return "<id@example>"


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
        )
        connection.set_secret("re_key")
        connection.save()
        return connection


@pytest.fixture
def make_person(organization: Any) -> Callable[..., Any]:
    def _make(email: str, *, first_name: str = "Kwame") -> Any:
        with tenant_context(organization=organization):
            company, _ = company_services.upsert_company(
                organization=organization,
                source="test",
                domain=email.split("@", 1)[1],
                name="Accra Adworks",
                industry="marketing agency",
                country="GH",
            )
            person, _ = contact_services.upsert_person(
                organization=organization,
                company=company,
                email=email,
                source="test",
                first_name=first_name,
                full_name=f"{first_name} Mensah",
                job_title="Managing Director",
            )
            return person

    return _make


@pytest.fixture
def campaign(organization: Any, mailbox: Any) -> Campaign:
    with tenant_context(organization=organization):
        created = Campaign.objects.create(
            organization=organization,
            name="Personalised campaign",
            approval_mode=ApprovalMode.AUTOMATIC,
            personalize_mode=PersonalizeMode.FIRST_STEP,
        )
        created.mailboxes.add(mailbox)
        services.add_step(
            campaign=created,
            subject="Template subject",
            body="Template body about reporting.",
        )
        services.add_step(
            campaign=created,
            subject="Template follow-up",
            body="Template nudge.",
            delay_days=3,
        )
        return created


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
# What the verifier refuses
# --------------------------------------------------------------------------- #


def test_a_good_message_is_accepted() -> None:
    verdict = personalization.verify(message(), source=MATERIAL, recipient_first_name="Kwame")

    assert verdict.accepted, verdict.problems


def test_a_fabricated_quote_rejects_the_whole_message() -> None:
    """The failure that defeats every other safeguard.

    A model that invents its own evidence has made the grounding check agree
    with it. So one bad quote loses the message, rather than losing that
    claim and keeping the rest -- a message with an invented sentence removed
    is a message nobody wrote.
    """
    bad = message(
        grounded_in=[
            Evidence(
                claim="They raised a Series A.",
                source_type="news",
                quote="Accra Adworks today announced a $4m Series A round",
            )
        ]
    )

    verdict = personalization.verify(bad, source=MATERIAL)

    assert not verdict.accepted
    assert verdict.fabricated_quotes
    assert "invented" in verdict.reason


def test_an_opening_with_no_quote_behind_it_is_rejected() -> None:
    """The opening is the only field allowed to claim anything about them."""
    verdict = personalization.verify(message(grounded_in=[]), source=MATERIAL)

    assert not verdict.accepted
    assert "no verified quote" in verdict.reason


def test_an_empty_opening_needs_no_quote() -> None:
    """A clearly generic message is a normal, honest outcome.

    If this failed, the agent's only way to pass would be to invent an
    observation -- which is the behaviour the whole module exists to stop.
    """
    verdict = personalization.verify(
        message(
            opening="",
            grounded_in=[],
            omitted_personalization="Nothing specific was known about this company.",
        ),
        source=MATERIAL,
    )

    assert verdict.accepted, verdict.problems


def test_an_invented_number_is_rejected() -> None:
    """The classic hallucination, and cheap to check."""
    verdict = personalization.verify(
        message(opening="Saw you grew 40% last year and are hiring in Accra."),
        source=MATERIAL,
    )

    assert not verdict.accepted
    assert "40%" in verdict.reason


def test_a_number_that_is_in_the_material_is_allowed() -> None:
    material = MATERIAL + '\nEvidence quote: "revenue grew 40% in 2025"\n'

    verdict = personalization.verify(
        message(opening="Saw revenue grew 40% in 2025 and you're hiring."),
        source=material,
    )

    assert verdict.accepted, verdict.problems


def test_ordinary_small_numbers_are_not_treated_as_claims() -> None:
    """Demanding a source for "two buyers" or "15 minutes" would reject every
    sensible message. Only figures that assert something specific are checked.
    """
    verdict = personalization.verify(
        message(
            opening="Saw you're hiring two paid media buyers.",
            body="Worth 15 minutes? We cover 3 reporting gaps most agencies hit.",
        ),
        source=MATERIAL,
    )

    assert verdict.accepted, verdict.problems


def test_a_claimed_relationship_is_rejected() -> None:
    """Worse than a generic email: the recipient can disprove it."""
    verdict = personalization.verify(
        message(body="Great speaking with you last week about reporting."),
        source=MATERIAL,
    )

    assert not verdict.accepted
    assert "relationship that does not exist" in verdict.reason


def test_a_template_tell_is_rejected() -> None:
    """Not a lie, but a recipient who reads it stops reading, so the message
    is worth no more than the template it replaced."""
    verdict = personalization.verify(
        message(body="I hope this email finds you well. We build reporting."),
        source=MATERIAL,
    )

    assert not verdict.accepted
    assert "template tell" in verdict.reason


def test_an_unfilled_placeholder_is_rejected() -> None:
    verdict = personalization.verify(
        message(body="Hi {{first_name}}, we build reporting for agencies."),
        source=MATERIAL,
    )

    assert not verdict.accepted
    assert "placeholder" in verdict.reason


def test_a_bracketed_instruction_is_rejected() -> None:
    verdict = personalization.verify(
        message(body="We build reporting [mention their recent hire] for agencies."),
        source=MATERIAL,
    )

    assert not verdict.accepted
    assert "placeholder" in verdict.reason


def test_greeting_a_name_we_do_not_have_is_rejected() -> None:
    """The message must not invent a name for somebody we only have an
    address for."""
    verdict = personalization.verify(
        message(body="Hi Daniel, we build reporting that keeps margin visible."),
        source=MATERIAL,
        recipient_first_name="",
    )

    assert not verdict.accepted
    assert "name we do not have" in verdict.reason


@pytest.mark.parametrize(
    ("body", "rejected"),
    [
        ("Hi Daniel, we build reporting for agencies.", True),
        ("Dear Kwame, we build reporting for agencies.", True),
        ("Hey Sarah, we build reporting for agencies.", True),
        # Ordinary greetings with no name must pass, or the agent could never
        # write a message for somebody we only have an address for.
        ("Hi there, we build reporting for agencies.", False),
        ("hello again, we build reporting for agencies.", False),
        ("We build reporting that keeps margin visible.", False),
    ],
)
def test_only_a_capitalised_name_after_a_greeting_is_rejected(body: str, rejected: bool) -> None:
    """The capital is the whole signal, and ``IGNORECASE`` would destroy it --
    it would lower-case the name pattern too and reject "hi there". Spelled
    out as cases because this is exactly the regex that regresses."""
    verdict = personalization.verify(message(body=body), source=MATERIAL, recipient_first_name="")

    assert verdict.accepted is not rejected, verdict.problems


def test_a_short_quote_does_not_count_as_grounding() -> None:
    """A four-character quote matches almost any text and proves nothing."""
    verdict = personalization.verify(
        message(
            grounded_in=[Evidence(claim="They are hiring.", source_type="page", quote="hiring")]
        ),
        source=MATERIAL,
    )

    assert not verdict.accepted


def test_a_quote_broken_across_lines_still_counts() -> None:
    """A model reproducing a quote across a line break is quoting faithfully."""
    verdict = personalization.verify(
        message(
            grounded_in=[
                Evidence(
                    claim="They are hiring two buyers.",
                    source_type="careers_page",
                    quote="We are hiring two paid media\n   buyers to join our Accra team",
                )
            ]
        ),
        source=MATERIAL,
    )

    assert verdict.accepted, verdict.problems


def test_a_message_with_no_body_is_rejected() -> None:
    verdict = personalization.verify(message(body=" "), source=MATERIAL)

    assert not verdict.accepted


# --------------------------------------------------------------------------- #
# Assembly
# --------------------------------------------------------------------------- #


def test_the_greeting_uses_the_name_when_there_is_one() -> None:
    subject, body = personalization.assemble(message(), recipient_first_name="Kwame")

    assert subject == "two new media buyers"
    assert body.startswith("Hi Kwame,")
    assert "two paid media buyers" in body
    assert body.rstrip().endswith("Is reporting something you do by hand today?")


@pytest.mark.parametrize(
    ("opening", "first_name", "expected"),
    [
        # The case the first real model output produced.
        ("Kwame, I saw you are hiring two buyers.", "Kwame", "I saw you are hiring two buyers."),
        (
            "Hi Kwame, I saw you are hiring two buyers.",
            "Kwame",
            "I saw you are hiring two buyers.",
        ),
        ("Kwame — I saw you are hiring.", "Kwame", "I saw you are hiring."),
        ("Hi there, I saw you are hiring.", "", "I saw you are hiring."),
        # Left alone: no salutation to remove.
        ("I saw you are hiring two buyers.", "Kwame", "I saw you are hiring two buyers."),
        ("Noticed Accra Adworks is hiring.", "", "Noticed Accra Adworks is hiring."),
        # A bare name is not stripped to nothing: an empty opening would be a
        # worse outcome than an odd one.
        ("Kwame", "Kwame", "Kwame"),
    ],
)
def test_a_greeting_the_model_added_is_removed(
    opening: str, first_name: str, expected: str
) -> None:
    """Found on the first real output, not in a unit test.

    The platform writes "Hi Kwame," and the model opened with "Kwame, I saw
    you are hiring...", so the message said his name twice in two lines.
    Grounded, truthful, and obviously machine-made to the one person who
    mattered. The prompt now says the greeting is added here; this is the
    belt to that braces, because a prompt instruction is a request.
    """
    assert personalization.strip_salutation(opening, first_name) == expected


def test_the_name_is_not_said_twice(organization: Any) -> None:
    _, body = personalization.assemble(
        message(opening="Kwame, I saw you're hiring two paid media buyers."),
        recipient_first_name="Kwame",
    )

    assert body.startswith("Hi Kwame,")
    assert body.count("Kwame") == 1
    assert "I saw you're hiring" in body


def test_the_greeting_omits_the_name_when_there_is_none() -> None:
    """Not "Hi there", which reads as a mail merge, and certainly not a guess."""
    _, body = personalization.assemble(message(), recipient_first_name="")

    assert body.startswith("Hi,")


def test_an_empty_opening_leaves_no_gap() -> None:
    _, body = personalization.assemble(message(opening=""), recipient_first_name="Kwame")

    assert "\n\n\n" not in body


# --------------------------------------------------------------------------- #
# The material is the definition of truth
# --------------------------------------------------------------------------- #


def test_the_material_contains_only_verified_research(organization: Any, make_person: Any) -> None:
    """A quote is grounded if it is in here and invented if it is not, so what
    goes in decides what the agent may assert. Raw page text is deliberately
    absent: a quote from a page proves provenance, not relevance."""
    person = make_person("kwame@accraadworks.example")

    with tenant_context(organization=organization):
        material = personalization.build_material(person=person, company=person.company)

    assert "Accra Adworks" in material
    assert "Managing Director" in material
    # No research exists for this company yet, so there is nothing to claim.
    assert "VERIFIED RESEARCH" not in material


def test_buying_signals_appear_in_the_material(organization: Any, make_person: Any) -> None:
    """Regression. Every test company here had no signals, so the branch that
    renders them was never executed -- and it read a field that does not
    exist. It raised the first time it met a real workspace.
    """
    from django.utils import timezone

    from apps.companies.signal_models import LeadSignal, SignalType

    person = make_person("kwame@accraadworks.example")
    with tenant_context(organization=organization):
        LeadSignal.objects.create(
            organization=organization,
            company=person.company,
            signal_type=SignalType.HIRING,
            title="Hiring two paid media buyers",
            description="Two roles posted on the careers page.",
            fingerprint="test-fingerprint",
            expires_at=timezone.now() + timedelta(days=30),
            evidence=[{"quote": "We are hiring two paid media buyers"}],
        )

        material = personalization.build_material(person=person, company=person.company)

    assert "BUYING SIGNALS" in material
    assert "Hiring two paid media buyers" in material
    assert "Two roles posted on the careers page." in material
    assert "We are hiring two paid media buyers" in material


def test_the_offer_appears_in_the_material(organization: Any, make_person: Any) -> None:
    person = make_person("kwame@accraadworks.example")
    with tenant_context(organization=organization):
        offer = Offer.objects.create(
            organization=organization,
            name="Free reporting audit",
            description="We review two months of campaign reporting.",
        )
        material = personalization.build_material(
            person=person, company=person.company, offer=offer
        )

    assert "Free reporting audit" in material
    assert "two months of campaign reporting" in material


# --------------------------------------------------------------------------- #
# Fallback behaviour, end to end
# --------------------------------------------------------------------------- #


def test_a_failed_agent_falls_back_to_the_template(
    organization: Any, make_person: Any, campaign: Any
) -> None:
    """A campaign that halts over one bad sentence is worse than one that
    sends the copy its owner wrote."""

    person = make_person("kwame@accraadworks.example")
    step = campaign.steps.first()

    with tenant_context(organization=organization):
        written = personalization.personalize(
            organization=organization,
            person=person,
            step=step,
            subject="Template subject",
            body="Template body about reporting.",
            provider=ExplodingProvider(AIProviderError("the model is unavailable")),
        )

    assert written.personalized is False
    assert written.subject == "Template subject"
    assert written.body == "Template body about reporting."
    assert "Used the template" in written.note


def test_a_rejected_message_falls_back_and_says_why(
    organization: Any, make_person: Any, campaign: Any
) -> None:
    person = make_person("kwame@accraadworks.example")
    step = campaign.steps.first()

    # A plausible message whose supporting quote was invented. Scripted
    # through the real stub provider so the runner's own path is exercised.
    fabricating = StubProvider(
        responses=[
            message(
                grounded_in=[
                    Evidence(
                        claim="They raised a Series A.",
                        source_type="news",
                        quote="Accra Adworks closed a $4m Series A this month",
                    )
                ]
            )
        ]
    )

    with tenant_context(organization=organization):
        written = personalization.personalize(
            organization=organization,
            person=person,
            step=step,
            subject="Template subject",
            body="Template body about reporting.",
            provider=fabricating,
        )

    assert written.personalized is False
    assert written.body == "Template body about reporting."
    assert "invented" in written.note


def test_the_outcome_is_recorded_on_the_message(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    """ "Was this personalised" is a question a customer asks about a campaign,
    and the answer must not depend on guessing from the text."""
    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("kwame@accraadworks.example")])
    when = workday()
    services.launch(campaign=campaign, now=when)

    planned = Message.all_objects.get(campaign=campaign)

    assert planned.personalized is True, "the stub provider returns a usable message"
    assert planned.step.is_first


def test_first_step_mode_leaves_the_follow_up_as_written(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    """Personalisation is one paid call per *message*. The opening has to
    survive a stranger's two-second judgement; a follow-up is read in the
    context of the first and works better short."""
    with tenant_context(organization=organization):
        enrollment = services.enroll(
            campaign=campaign, people=[make_person("kwame@accraadworks.example")]
        ).enrolled[0]
    when = workday()
    services.launch(campaign=campaign, now=when)

    first = Message.all_objects.get(campaign=campaign)
    scheduler.send_one(first, now=when, provider=RecordingProvider())
    enrollment.refresh_from_db()
    second = scheduler.plan_next(enrollment, now=when)

    assert first.personalized is True
    assert second.personalized is False
    assert second.subject == "Template follow-up"
    assert second.body == "Template nudge."


def test_none_mode_never_calls_the_agent(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    campaign.personalize_mode = PersonalizeMode.NONE
    campaign.save(update_fields=["personalize_mode"])
    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("kwame@accraadworks.example")])
    services.launch(campaign=campaign, now=workday())

    planned = Message.all_objects.get(campaign=campaign)

    assert planned.personalized is False
    assert planned.subject == "Template subject"
    assert planned.personalization_note == ""


def test_every_step_mode_personalises_the_follow_up(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    campaign.personalize_mode = PersonalizeMode.EVERY_STEP
    campaign.save(update_fields=["personalize_mode"])
    with tenant_context(organization=organization):
        enrollment = services.enroll(
            campaign=campaign, people=[make_person("kwame@accraadworks.example")]
        ).enrolled[0]
    when = workday()
    services.launch(campaign=campaign, now=when)
    first = Message.all_objects.get(campaign=campaign)
    scheduler.send_one(first, now=when, provider=RecordingProvider())
    enrollment.refresh_from_db()

    second = scheduler.plan_next(enrollment, now=when)

    assert second.personalized is True


# --------------------------------------------------------------------------- #
# Pre-launch (section 36)
# --------------------------------------------------------------------------- #


def test_the_preview_creates_no_messages(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    """Previewing twice must not consume a step or change what is sent."""
    with tenant_context(organization=organization):
        services.enroll(
            campaign=campaign,
            people=[make_person(f"p{i}@accraadworks.example") for i in range(4)],
        )

        samples = personalization.preview(campaign=campaign)
        personalization.preview(campaign=campaign)

    assert len(samples) == personalization.SAMPLE_COUNT
    assert Message.all_objects.filter(campaign=campaign).count() == 0


def test_the_preview_uses_real_enrolments(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    """A sample built from a fictional prospect shows how the agent writes,
    not whether it has anything to say about this list -- and having nothing
    to say is the thing worth discovering before launch."""
    with tenant_context(organization=organization):
        person = make_person("kwame@accraadworks.example")
        services.enroll(campaign=campaign, people=[person])

        samples = personalization.preview(campaign=campaign)

    assert [sample["to"] for sample in samples] == [person.email]
    assert samples[0]["personalized"] is True


def test_the_preview_says_so_when_personalisation_is_off(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    campaign.personalize_mode = PersonalizeMode.NONE
    campaign.save(update_fields=["personalize_mode"])
    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("kwame@accraadworks.example")])

        samples = personalization.preview(campaign=campaign)

    assert samples[0]["personalized"] is False
    assert "template as written" in samples[0]["note"]


def test_the_estimate_reports_an_ai_cost(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    """Section 36 requires an estimated AI cost before launch, not after."""
    with tenant_context(organization=organization):
        services.enroll(
            campaign=campaign,
            people=[make_person(f"q{i}@accraadworks.example") for i in range(5)],
        )
        numbers = services.estimate(campaign=campaign)

    assert numbers["personalize_mode"] == PersonalizeMode.FIRST_STEP
    assert numbers["personalized_steps"] == 1
    assert numbers["estimated_ai_cost_micro_usd"] > 0


def test_the_cost_is_zero_when_nothing_will_be_personalised(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    """The honest answer rather than a floor."""
    campaign.personalize_mode = PersonalizeMode.NONE
    campaign.save(update_fields=["personalize_mode"])
    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("kwame@accraadworks.example")])
        numbers = services.estimate(campaign=campaign)

    assert numbers["estimated_ai_cost_micro_usd"] == 0


def test_the_cost_scales_with_the_audience(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("one@accraadworks.example")])
        small = services.estimate(campaign=campaign)["estimated_ai_cost_micro_usd"]
        services.enroll(
            campaign=campaign,
            people=[make_person(f"r{i}@accraadworks.example") for i in range(9)],
        )
        large = services.estimate(campaign=campaign)["estimated_ai_cost_micro_usd"]

    assert large > small * 5


def test_every_step_mode_costs_more_than_first_step(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    """The reason FIRST_STEP is the default."""
    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("kwame@accraadworks.example")])
        first_step = services.estimate(campaign=campaign)["estimated_ai_cost_micro_usd"]
        campaign.personalize_mode = PersonalizeMode.EVERY_STEP
        campaign.save(update_fields=["personalize_mode"])
        every_step = services.estimate(campaign=campaign)["estimated_ai_cost_micro_usd"]

    assert every_step == first_step * 2, "two steps, so twice the calls"


# --------------------------------------------------------------------------- #
# The prospect's language
# --------------------------------------------------------------------------- #


class _Where:
    def __init__(self, country: str = "") -> None:
        self.country = country
        self.company = None


def test_language_follows_the_country_only_where_one_language_dominates() -> None:
    from apps.campaigns import language

    assert language.prospect_language(person=_Where("SN")) == "fr"
    assert language.prospect_language(person=_Where("AO")) == "pt"
    assert language.prospect_language(person=_Where("NG")) == "en"
    # Mixed or unknown places give no answer, so the template's own language is kept.
    assert language.prospect_language(person=_Where("CH")) == ""
    assert language.prospect_language(person=_Where("")) == ""


def test_the_pages_declared_language_beats_the_country(organization: Any, make_person: Any) -> None:
    from apps.campaigns import language
    from apps.intelligence.models import WebsiteSnapshot

    person = make_person("amadou@dakarshop.example")
    company = person.company
    with tenant_context(organization=organization):
        WebsiteSnapshot.objects.create(
            organization=organization,
            company=company,
            requested_url="https://dakarshop.example/",
            language="en-GB",
        )
    company.country = "SN"
    assert language.prospect_language(person=person, company=company) == "en"


def test_the_greeting_is_written_in_the_prospects_language() -> None:
    plain = message(opening="")
    _, fr = personalization.assemble(plain, recipient_first_name="Awa", language="fr")
    assert fr.startswith("Bonjour Awa,")
    _, es = personalization.assemble(plain, recipient_first_name="", language="es")
    assert es.startswith("Hola,")
    _, fallback = personalization.assemble(plain, recipient_first_name="Kwame", language="de")
    assert fallback.startswith("Hi Kwame,")


def test_a_model_greeting_in_french_is_not_doubled() -> None:
    opening = personalization.strip_salutation("Bonjour Awa, vous recrutez deux acheteurs.", "Awa")
    assert opening == "Vous recrutez deux acheteurs."


def test_a_french_template_tell_rejects_the_message() -> None:
    verdict = personalization.verify(
        message(body="J'espère que vous allez bien. Nous construisons des rapports."),
        source="We are hiring two paid media buyers to join our Accra team",
    )
    assert not verdict.accepted


def test_a_named_greeting_without_a_name_is_caught_in_french() -> None:
    verdict = personalization.verify(
        message(body="Bonjour Amadou, nous construisons des rapports."),
        source="We are hiring two paid media buyers to join our Accra team",
        recipient_first_name="",
    )
    assert not verdict.accepted


def test_the_language_note_goes_in_the_instructions_not_the_fenced_content() -> None:
    from apps.ai import language as ai_language
    from apps.ai.prompts import get_prompt
    from apps.ai.runner import build_completion_request

    request = build_completion_request(
        prompt=get_prompt("message_personalization"),
        user_content="MATERIAL",
        language_note=ai_language.recipient_note("fr"),
    )
    assert "in French" in request.instructions
    assert "French" not in request.user_content
    assert "language of the template" in ai_language.recipient_note("")
    assert ai_language.reader_note("en") == ""
    assert "Portuguese" in ai_language.reader_note("pt")


# --------------------------------------------------------------------------- #
# The fallback, in the prospect's language
# --------------------------------------------------------------------------- #

ENGLISH_BODY = (
    "We build reporting that keeps per-account margin visible as your team grows. "
    "Plans start at 40 dollars a month, and you can see more at https://example.com/plans."
)


def test_the_template_language_is_detected() -> None:
    from apps.campaigns import language

    assert language.detect_language(ENGLISH_BODY) == "en"
    assert (
        language.detect_language(
            "Nous construisons des rapports que vous pouvez lire avec votre équipe, "
            "pour que la marge soit visible et que nous soyons utiles."
        )
        == "fr"
    )
    assert language.detect_language("ok") == ""


def test_a_translation_may_not_change_figures_or_links() -> None:
    from apps.ai.schemas import TranslatedTemplate

    good = TranslatedTemplate(
        subject="Rapports",
        body=(
            "Nous construisons des rapports qui gardent la marge par compte visible. "
            "Les forfaits débutent à 40 dollars par mois : https://example.com/plans."
        ),
    )
    assert personalization.translation_problems("Reports", ENGLISH_BODY, good) == []

    changed = TranslatedTemplate(
        subject="Rapports",
        body=good.body.replace("40", "20"),
    )
    assert "figures" in " ".join(
        personalization.translation_problems("Reports", ENGLISH_BODY, changed)
    )

    other_link = TranslatedTemplate(subject="Rapports", body=good.body.replace("plans", "offers"))
    assert "links" in " ".join(
        personalization.translation_problems("Reports", ENGLISH_BODY, other_link)
    )


def test_the_template_is_translated_only_when_it_is_in_another_language(
    organization: Any,
) -> None:
    from apps.ai.schemas import TranslatedTemplate

    french = TranslatedTemplate(
        subject="Rapports",
        body=(
            "Nous construisons des rapports qui gardent la marge par compte visible. "
            "Les forfaits débutent à 40 dollars par mois : https://example.com/plans."
        ),
    )
    with tenant_context(organization=organization):
        _, body, note = personalization.translate_template_for(
            organization=organization,
            subject="Reports",
            body=ENGLISH_BODY,
            language="fr",
            provider=StubProvider(responses=[french]),
        )
        assert body == french.body and "French" in note

        # Same language, unknown language: sent as written, no model call.
        for language in ("en", ""):
            assert personalization.translate_template_for(
                organization=organization,
                subject="Reports",
                body=ENGLISH_BODY,
                language=language,
                provider=ExplodingProvider(AIProviderError("must not be called")),
            ) == ("Reports", ENGLISH_BODY, "")

        # A failing model leaves the template alone.
        assert personalization.translate_template_for(
            organization=organization,
            subject="Reports",
            body=ENGLISH_BODY,
            language="fr",
            provider=ExplodingProvider(AIProviderError("down")),
        ) == ("Reports", ENGLISH_BODY, "")
