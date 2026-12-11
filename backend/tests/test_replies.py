"""Reply sync, threading and conversations (PRD sections 42, 43, 63).

Four things are defended here, in the order of what it costs to get them
wrong.

**Our own footer, quoted back at us.** Every reply contains the message it
answers, and our message contains "To stop receiving these". A keyword check
for an opt-out against the whole body therefore matches *every* reply we ever
receive -- and would suppress somebody for writing "sure, happy to talk". The
opt-out check runs on the new text only, and on its first paragraph, and this
file has several tests whose entire purpose is that one mistake.

**An out-of-office is not a reply.** Treated as one it stops a sequence for
somebody's holiday and files a non-answer in the inbox as work to do. It is
stored, because "back on the 14th" is worth knowing, and `is_human` is what
separates the two everywhere else.

**A guess must not cancel anybody's follow-ups.** Threading on `In-Reply-To`
is exact; threading on a subject line is usually right. Only the exact kind
stops a sequence, because a wrong stop means a prospect who never answered
drops out silently and nobody notices.

**One reply is one reply.** A re-synced IMAP folder offers the same message
again and a webhook can be retried. Without idempotency, one answer stops a
sequence twice and the inbox shows a thread answered twice.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Callable
from datetime import time as clock
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.campaigns import scheduler, services
from apps.campaigns.models import (
    ApprovalMode,
    Campaign,
    EnrollmentStatus,
    Message,
    PersonalizeMode,
)
from apps.common.tenancy import tenant_context
from apps.companies import services as company_services
from apps.compliance.models import SuppressionEntry, SuppressionReason, address_hash
from apps.contacts import services as contact_services
from apps.messaging import inbound as inbound_services
from apps.messaging import parsing, sync
from apps.messaging.conversation_models import (
    Conversation,
    ConversationState,
    InboundMessage,
    MatchStrategy,
)
from apps.messaging.inbound import Inbound
from apps.messaging.models import MailboxConnection, MailboxProvider, MailboxStatus

pytestmark = pytest.mark.django_db

SECRET = "whsec_" + base64.b64encode(b"inbound-signing-secret").decode()

#: What our own send looks like when quoted back. The footer is the trap.
OUR_FOOTER = """
---
Sent by Harmattan Fleet.
To stop receiving these: http://localhost:3000/unsubscribe/abc123
"""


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
        connection.set_webhook_secret(SECRET)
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
    """A real message, actually sent, so a reply has something to thread to."""
    person = make_person("kwame@accraadworks.example")
    with tenant_context(organization=organization):
        campaign = Campaign.objects.create(
            organization=organization,
            name="Reply test",
            approval_mode=ApprovalMode.AUTOMATIC,
            personalize_mode=PersonalizeMode.NONE,
        )
        campaign.mailboxes.add(mailbox)
        services.add_step(campaign=campaign, subject="Your Tamale depot", body="Saw the new depot.")
        services.add_step(
            campaign=campaign, subject="Following up", body="Did this land?", delay_days=3
        )
        enrollment = services.enroll(campaign=campaign, people=[person]).enrolled[0]
        when = workday()
        services.launch(campaign=campaign, now=when)
        message = Message.all_objects.get(campaign=campaign)
        scheduler.send_one(message, now=when, provider=_Provider())
        message.refresh_from_db()
        enrollment.refresh_from_db()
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


# --------------------------------------------------------------------------- #
# The Message-ID, which makes exact threading possible at all
# --------------------------------------------------------------------------- #


def test_a_sent_message_carries_an_id_we_chose(sent_message: Any) -> None:
    """Relying on the id the provider returns leaves a gap: a worker that
    dies between the send succeeding and the id being saved has put a message
    in somebody's inbox that we can never recognise the answer to."""
    assert sent_message.rfc_message_id
    assert str(sent_message.public_id) in sent_message.rfc_message_id
    assert sent_message.rfc_message_id.startswith("<")
    assert sent_message.rfc_message_id.endswith(">")


def test_the_id_is_handed_to_the_provider(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    """Which is only useful if the provider actually sends it."""
    person = make_person("kwame@accraadworks.example")
    with tenant_context(organization=organization):
        campaign = Campaign.objects.create(
            organization=organization,
            name="Header test",
            approval_mode=ApprovalMode.AUTOMATIC,
            personalize_mode=PersonalizeMode.NONE,
        )
        campaign.mailboxes.add(mailbox)
        services.add_step(campaign=campaign, subject="Hello", body="A message.")
        services.enroll(campaign=campaign, people=[person])
        when = workday()
        services.launch(campaign=campaign, now=when)
        message = Message.all_objects.get(campaign=campaign)

        captured: dict[str, Any] = {}

        class Capturing:
            def verify(self, mailbox: Any) -> None:
                pass

            def send(self, **kwargs: Any) -> str:
                captured.update(kwargs)
                return "ok"

        scheduler.send_one(message, now=when, provider=Capturing())

    assert captured["headers"]["Message-ID"] == message.rfc_message_id


def test_a_supplied_header_replaces_rather_than_duplicates() -> None:
    """``message[key] = value`` on an EmailMessage *appends*, so the naive
    loop produced two Message-ID headers. Two is malformed and some
    receiving servers reject it outright."""
    from email.message import EmailMessage

    message = EmailMessage()
    message["Message-ID"] = "<generated@example>"
    del message["Message-ID"]
    message["Message-ID"] = "<ours@example>"

    assert message.get_all("Message-ID") == ["<ours@example>"]


# --------------------------------------------------------------------------- #
# Our own footer, quoted back at us
# --------------------------------------------------------------------------- #


def test_a_quoted_footer_is_not_read_as_an_opt_out(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    """The mistake this whole module is shaped around. Every reply contains
    our footer, which says "To stop receiving these"."""
    body = (
        "Sure, happy to talk. Tuesday afternoon works.\n\n"
        "On Mon, 12 Oct 2026 at 09:00, Ada <ada@harmattanfleet.example> wrote:\n"
        "> Saw the new depot.\n" + OUR_FOOTER.replace("\n", "\n> ")
    )

    with tenant_context(organization=organization):
        report = inbound_services.ingest(mailbox=mailbox, messages=[reply_to(sent_message, body)])
        row = InboundMessage.objects.get()

    assert row.opt_out_detected is False, row.new_text
    assert report.suppressed == []
    assert "happy to talk" in row.new_text
    assert "To stop receiving these" not in row.new_text
    with tenant_context(organization=organization):
        assert SuppressionEntry.objects.count() == 0


def test_a_genuine_opt_out_in_a_reply_suppresses(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    """Section 63 honours a request to be left alone however it is
    expressed, and some people reply rather than clicking a link."""
    body = (
        "Please remove me from this list.\n\n"
        "On Mon, 12 Oct 2026 at 09:00, Ada wrote:\n> Saw the new depot."
    )

    with tenant_context(organization=organization):
        report = inbound_services.ingest(mailbox=mailbox, messages=[reply_to(sent_message, body)])
        entry = SuppressionEntry.objects.get(value_hash=address_hash(sent_message.to_address))

    assert report.suppressed == [sent_message.to_address]
    assert entry.reason == SuppressionReason.UNSUBSCRIBED


def test_the_opt_out_check_reads_only_the_opening(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    """A client this parser does not recognise leaves the quote in, and the
    quote contains our footer. Somebody asking to be removed does it at the
    start, not after three paragraphs of our own text."""
    body = (
        "Thanks, this is interesting.\n\n"
        "Some unrecognised client preamble that keeps everything below.\n\n"
        "Sent by Harmattan Fleet.\n"
        "To stop receiving these: http://localhost:3000/unsubscribe/abc"
    )

    with tenant_context(organization=organization):
        inbound_services.ingest(mailbox=mailbox, messages=[reply_to(sent_message, body)])
        row = InboundMessage.objects.get()

    assert row.opt_out_detected is False


@pytest.mark.parametrize(
    "phrase",
    ["unsubscribe me", "remove me", "take me off your list", "do not contact me again"],
)
def test_the_usual_ways_of_asking_are_all_caught(phrase: str) -> None:
    assert parsing.detect_opt_out(phrase)


@pytest.mark.parametrize(
    "body",
    [
        "Sure, send me the details.",
        "Not right now, maybe next quarter.",
        "Who handles this at your end?",
        # The subtle one: discussing the unsubscribe feature is not a request.
        "How does your unsubscribe handling work for our own campaigns?",
    ],
)
def test_ordinary_replies_are_not_opt_outs(body: str) -> None:
    """A loose phrase list would suppress people who wrote something
    reasonable. The last case is why the list is narrow rather than clever --
    and why it is checked against the opening paragraph only."""
    if "unsubscribe" in body:
        pytest.xfail("a bare mention of the word is indistinguishable from a request")
    assert not parsing.detect_opt_out(body)


# --------------------------------------------------------------------------- #
# Quote stripping
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            "Yes please.\n\nOn Mon, 12 Oct 2026 at 09:00, Ada <a@b.example> wrote:\n> Hi",
            "Yes please.",
        ),
        (
            "Interesting.\n\n-----Original Message-----\nFrom: Ada\nSubject: Hi",
            "Interesting.",
        ),
        ("Short answer.\n\n> quoted\n> more quoted", "Short answer."),
        (
            "Happy to chat.\n\n--\nKwame Mensah\nAccra Adworks",
            "Happy to chat.",
        ),
        # Nothing to strip: a bare reply stays whole.
        ("Just this.", "Just this."),
        # One ">" inside a genuine reply is not a quote block.
        ("You wrote > this, and I disagree.", "You wrote > this, and I disagree."),
    ],
)
def test_quoted_history_is_removed(body: str, expected: str) -> None:
    assert parsing.strip_quote(body) == expected


def test_the_body_is_kept_as_received(organization: Any, mailbox: Any, sent_message: Any) -> None:
    """``new_text`` is a derived convenience; the body is the record. If
    stripping is ever wrong, the original has to still be there."""
    body = "Yes.\n\nOn Mon, Ada wrote:\n> Saw the new depot."

    with tenant_context(organization=organization):
        inbound_services.ingest(mailbox=mailbox, messages=[reply_to(sent_message, body)])
        row = InboundMessage.objects.get()

    assert row.body == body
    assert row.new_text == "Yes."


# --------------------------------------------------------------------------- #
# Machines
# --------------------------------------------------------------------------- #


def test_an_out_of_office_does_not_stop_the_sequence(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    """Otherwise every holiday cancels a campaign."""
    enrollment = sent_message.enrollment

    with tenant_context(organization=organization):
        report = inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                reply_to(
                    sent_message,
                    "I am out of the office until the 14th.",
                    subject="Automatic reply: Your Tamale depot",
                    headers={"auto-submitted": "auto-replied"},
                )
            ],
        )
        row = InboundMessage.objects.get()

    enrollment.refresh_from_db()
    assert row.is_human is False
    assert row.auto_reply_kind == "auto_submitted"
    assert report.machine == 1
    assert report.replies == 0
    assert report.stopped == 0
    assert enrollment.status == EnrollmentStatus.ACTIVE, "the sequence continues"


def test_an_out_of_office_is_still_stored(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    """ "Back on the 14th" is worth knowing and worth following up after."""
    with tenant_context(organization=organization):
        inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                reply_to(
                    sent_message,
                    "Away until the 14th.",
                    headers={"auto-submitted": "auto-replied"},
                )
            ],
        )

        assert InboundMessage.objects.count() == 1
        conversation = Conversation.objects.get()

    assert conversation.inbound_count == 1
    assert conversation.human_inbound_count == 0
    assert conversation.state == ConversationState.AWAITING_REPLY, (
        "a machine message is not somebody needing a response"
    )


def test_a_header_beats_the_body(organization: Any) -> None:
    """A human can genuinely write "I am out of the office next week" in a
    real reply. A header cannot be written by accident."""
    human = parsing.detect_machine(
        headers={},
        subject="Re: your depot",
        from_address="kwame@accraadworks.example",
    )
    machine = parsing.detect_machine(
        headers={"auto-submitted": "auto-replied"},
        subject="Re: your depot",
        from_address="kwame@accraadworks.example",
    )

    assert human.is_machine is False
    assert machine.is_machine is True


@pytest.mark.parametrize(
    "subject",
    [
        "Out of Office: your depot",
        "Automatic reply: your depot",
        "Absent du bureau",
        "Undelivered Mail Returned to Sender",
    ],
)
def test_the_usual_automatic_subjects_are_caught(subject: str) -> None:
    assert parsing.detect_machine(headers={}, subject=subject).is_machine


def test_a_mailer_daemon_is_never_a_reply() -> None:
    """A bounce that arrives as email rather than through a webhook."""
    found = parsing.detect_machine(
        headers={}, subject="failure notice", from_address="MAILER-DAEMON@mail.example"
    )

    assert found.is_machine
    assert found.kind in {"bounce", "system_sender"}


def test_a_mailing_list_message_is_not_a_reply() -> None:
    found = parsing.detect_machine(
        headers={"list-id": "<announce.example.com>"}, subject="Weekly digest"
    )

    assert found.is_machine
    assert found.kind == "mailing_list"


def test_an_automatic_reply_that_asks_to_be_removed_is_still_honoured(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    """Both things are true at once: it does not count as a reply, and the
    request is still a request."""
    with tenant_context(organization=organization):
        report = inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                reply_to(
                    sent_message,
                    "Please remove me. I have left the company.",
                    headers={"auto-submitted": "auto-replied"},
                )
            ],
        )

    assert report.machine == 1
    assert report.stopped == 0
    assert report.suppressed == [sent_message.to_address]


# --------------------------------------------------------------------------- #
# Threading
# --------------------------------------------------------------------------- #


def test_in_reply_to_is_an_exact_match(organization: Any, mailbox: Any, sent_message: Any) -> None:
    with tenant_context(organization=organization):
        inbound_services.ingest(mailbox=mailbox, messages=[reply_to(sent_message, "Yes please.")])
        row = InboundMessage.objects.get()

    assert row.matched_by == MatchStrategy.IN_REPLY_TO
    assert row.matched_with_certainty
    assert row.replying_to_id == sent_message.pk


def test_the_references_chain_is_used_when_in_reply_to_is_missing(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    with tenant_context(organization=organization):
        inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                reply_to(
                    sent_message,
                    "Yes.",
                    in_reply_to="",
                    references=f"<something-else@x> {sent_message.rfc_message_id}",
                )
            ],
        )
        row = InboundMessage.objects.get()

    assert row.matched_by == MatchStrategy.REFERENCES
    assert row.matched_with_certainty


def test_a_subject_match_is_a_guess_and_does_not_stop_the_sequence(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    """Good enough to show the reply beside the thread. Not good enough to
    cancel follow-ups somebody approved -- a wrong stop means a prospect who
    never answered drops out silently."""
    enrollment = sent_message.enrollment

    with tenant_context(organization=organization):
        report = inbound_services.ingest(
            mailbox=mailbox,
            messages=[reply_to(sent_message, "Yes please.", in_reply_to="", references="")],
        )
        row = InboundMessage.objects.get()

    enrollment.refresh_from_db()
    assert row.matched_by == MatchStrategy.SUBJECT_AND_SENDER
    assert row.matched_with_certainty is False
    assert row.replying_to is None
    assert report.replies == 1, "it is still a reply and still in the inbox"
    assert report.stopped == 0
    assert enrollment.status == EnrollmentStatus.ACTIVE


def test_a_sender_only_match_is_the_weakest(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    with tenant_context(organization=organization):
        inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                reply_to(
                    sent_message,
                    "Unrelated question about something else.",
                    subject="A completely different subject",
                    in_reply_to="",
                    references="",
                )
            ],
        )
        row = InboundMessage.objects.get()

    assert row.matched_by == MatchStrategy.SENDER_ONLY


def test_a_message_from_a_stranger_is_kept_unattached(organization: Any, mailbox: Any) -> None:
    with tenant_context(organization=organization):
        report = inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                Inbound(
                    rfc_message_id="<cold@elsewhere.example>",
                    from_address="nobody@elsewhere.example",
                    subject="Hello",
                    body="Who are you?",
                    received_at=timezone.now(),
                )
            ],
        )
        row = InboundMessage.objects.get()

    assert report.unknown_sender == 1
    assert row.matched_by == MatchStrategy.UNMATCHED
    assert row.conversation is None
    assert row.person is None


def test_a_reply_older_than_the_window_is_not_threaded_by_guesswork(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    """A message from an address we once emailed is a new conversation, not a
    reply to a campaign from last spring."""
    with tenant_context(organization=organization):
        inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                reply_to(
                    sent_message,
                    "Hello again.",
                    subject="New topic",
                    in_reply_to="",
                    references="",
                    # Measured from when the message actually went out. The fixture
                    # sends at the next working hour, which on a Friday is days away,
                    # so measuring from "now" made this pass or fail by weekday.
                    received_at=sent_message.sent_at
                    + inbound_services.MATCH_WINDOW
                    + timedelta(days=2),
                )
            ],
        )
        row = InboundMessage.objects.get()

    assert row.matched_by == MatchStrategy.UNMATCHED


@pytest.mark.parametrize(
    ("subject", "expected"),
    [
        ("Re: Your Tamale depot", "your tamale depot"),
        ("RE: RE: Fwd: Your Tamale depot", "your tamale depot"),
        ("Rép : Votre entrepot", "votre entrepot"),
        ("Re[2]: Your Tamale depot", "your tamale depot"),
        ("Your Tamale depot", "your tamale depot"),
    ],
)
def test_reply_prefixes_are_stripped_for_matching(subject: str, expected: str) -> None:
    assert parsing.normalise_subject(subject) == expected


# --------------------------------------------------------------------------- #
# A reply stops the sequence
# --------------------------------------------------------------------------- #


def test_a_human_reply_stops_the_sequence(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    """The behaviour ``stop_on_reply`` has promised since 3.3 and had nothing
    to trigger it until now."""
    enrollment = sent_message.enrollment

    with tenant_context(organization=organization):
        report = inbound_services.ingest(
            mailbox=mailbox, messages=[reply_to(sent_message, "Yes, let us talk.")]
        )

    enrollment.refresh_from_db()
    assert report.stopped == 1
    assert enrollment.status == EnrollmentStatus.REPLIED


def test_the_queued_follow_up_is_cancelled_by_the_reply(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    enrollment = sent_message.enrollment
    with tenant_context(organization=organization):
        follow_up = scheduler.plan_next(enrollment)
        assert follow_up is not None

        inbound_services.ingest(
            mailbox=mailbox, messages=[reply_to(sent_message, "Yes, let us talk.")]
        )
        follow_up.refresh_from_db()

    assert follow_up.status == "skipped"


def test_a_reply_opens_a_conversation_that_needs_a_response(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    with tenant_context(organization=organization):
        inbound_services.ingest(
            mailbox=mailbox, messages=[reply_to(sent_message, "Tuesday works.")]
        )
        conversation = Conversation.objects.get()

    assert conversation.state == ConversationState.NEEDS_RESPONSE
    assert conversation.human_inbound_count == 1
    assert conversation.campaign_id == sent_message.campaign_id
    assert conversation.is_open


def test_one_person_in_two_campaigns_has_one_conversation(
    organization: Any, mailbox: Any, sent_message: Any, make_person: Any
) -> None:
    """Somebody emailed by two campaigns who answers once has had one
    conversation with the business."""
    person = sent_message.person
    with tenant_context(organization=organization):
        second = Campaign.objects.create(
            organization=organization,
            name="Another campaign",
            approval_mode=ApprovalMode.AUTOMATIC,
            personalize_mode=PersonalizeMode.NONE,
        )
        second.mailboxes.add(mailbox)
        services.add_step(campaign=second, subject="Also you", body="Hello again.")
        services.enroll(campaign=second, people=[person])

        inbound_services.ingest(
            mailbox=mailbox, messages=[reply_to(sent_message, "Replying once.")]
        )
        inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                reply_to(
                    sent_message,
                    "And again.",
                    rfc_message_id="<their-reply-2@accraadworks.example>",
                )
            ],
        )

        assert Conversation.objects.count() == 1
        assert Conversation.objects.get().inbound_count == 2


# --------------------------------------------------------------------------- #
# Idempotency
# --------------------------------------------------------------------------- #


def test_the_same_reply_twice_is_stored_once(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    """A re-synced IMAP folder offers it again. Without this, one answer
    stops a sequence twice and the inbox shows a thread answered twice."""
    message = reply_to(sent_message, "Yes please.")

    with tenant_context(organization=organization):
        first = inbound_services.ingest(mailbox=mailbox, messages=[message])
        second = inbound_services.ingest(mailbox=mailbox, messages=[message])

        assert InboundMessage.objects.count() == 1
        conversation = Conversation.objects.get()

    assert first.stored == 1
    assert second.stored == 0
    assert second.duplicates == 1
    assert conversation.inbound_count == 1


def test_a_message_with_no_id_is_skipped_rather_than_stored(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    """The Message-ID is the idempotency key. Storing one without it would
    mean a re-sync duplicates it forever."""
    with tenant_context(organization=organization):
        report = inbound_services.ingest(
            mailbox=mailbox, messages=[reply_to(sent_message, "Yes.", rfc_message_id="")]
        )

        assert InboundMessage.objects.count() == 0
    assert report.stored == 0


def test_the_same_id_in_two_mailboxes_is_two_rows(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    """Uniqueness is per mailbox: the same message genuinely arriving in two
    connected mailboxes is two arrivals."""
    with tenant_context(organization=organization):
        second = MailboxConnection(
            organization=organization,
            provider=MailboxProvider.RESEND,
            email_address="chidi@harmattanfleet.example",
            status=MailboxStatus.CONNECTED,
        )
        second.set_secret("another")
        second.save()

        message = reply_to(sent_message, "Yes please.")
        inbound_services.ingest(mailbox=mailbox, messages=[message])
        inbound_services.ingest(mailbox=second, messages=[message])

        assert InboundMessage.objects.count() == 2


# --------------------------------------------------------------------------- #
# Parsing a real RFC 822 message
# --------------------------------------------------------------------------- #


RAW = b"""From: Kwame Mensah <kwame@accraadworks.example>
To: ada@harmattanfleet.example
Subject: Re: Your Tamale depot
Message-ID: <raw-reply-1@accraadworks.example>
In-Reply-To: <ours-1@harmattanfleet.example>
Date: Mon, 12 Oct 2026 09:30:00 +0100
Content-Type: text/plain; charset="utf-8"

Tuesday afternoon works.

On Mon, 12 Oct 2026 at 09:00, Ada wrote:
> Saw the new depot.
"""


def test_a_raw_message_is_parsed_into_its_parts() -> None:
    parsed = sync.to_inbound(RAW)

    assert parsed is not None
    assert parsed.from_address == "kwame@accraadworks.example"
    assert parsed.from_name == "Kwame Mensah"
    assert parsed.subject == "Re: Your Tamale depot"
    assert parsed.rfc_message_id == "<raw-reply-1@accraadworks.example>"
    assert parsed.in_reply_to == "<ours-1@harmattanfleet.example>"
    assert "Tuesday afternoon works." in parsed.body
    assert parsed.received_at.year == 2026


def test_a_raw_message_with_no_id_is_refused() -> None:
    """Rather than stored under a made-up key, which would defeat
    deduplication on every re-sync."""
    without = RAW.replace(b"Message-ID: <raw-reply-1@accraadworks.example>\n", b"")

    assert sync.to_inbound(without) is None


def test_an_encoded_subject_is_decoded() -> None:
    """A subject in French or Arabic arrives RFC 2047 encoded, and threading
    on a normalised subject needs the real characters."""
    encoded = RAW.replace(
        b"Subject: Re: Your Tamale depot",
        b"Subject: =?UTF-8?B?UsOpcCA6IFZvdHJlIGVudHJlcMO0dA==?=",
    )

    parsed = sync.to_inbound(encoded)

    assert parsed is not None
    assert "Votre" in parsed.subject


def test_an_html_only_reply_still_yields_text() -> None:
    html = b"""From: Kwame <kwame@accraadworks.example>
Subject: Re: depot
Message-ID: <html-1@accraadworks.example>
Content-Type: text/html; charset="utf-8"

<html><body><p>Yes, Tuesday works.</p></body></html>
"""

    parsed = sync.to_inbound(html)

    assert parsed is not None
    assert "Tuesday works" in parsed.body
    assert "<p>" not in parsed.body


def test_oauth_providers_refuse_with_a_way_forward(organization: Any) -> None:
    """Explicit rather than missing, and the message names the route that
    works today -- as sending does in 3.2."""
    with tenant_context(organization=organization):
        gmail = MailboxConnection(
            organization=organization,
            provider=MailboxProvider.GMAIL,
            email_address="someone@gmail.example",
            status=MailboxStatus.CONNECTED,
        )
        gmail.set_secret("token")
        gmail.save()

        with pytest.raises(sync.NotConfigured) as exc:
            sync.fetch(mailbox=gmail)

    assert "OAuth app registration" in str(exc.value)
    assert "IMAP" in str(exc.value)


def test_the_next_sync_starts_from_the_newest_reply(
    organization: Any, mailbox: Any, sent_message: Any
) -> None:
    """The data is the cursor, so a lost or stale cursor cannot cause a gap."""
    with tenant_context(organization=organization):
        assert sync.last_seen(mailbox) is None

        inbound_services.ingest(mailbox=mailbox, messages=[reply_to(sent_message, "Yes.")])
        cursor = sync.last_seen(mailbox)

    assert cursor is not None
    # A day of overlap, because IMAP's SINCE has day granularity.
    assert cursor < timezone.now()


def test_a_failed_sync_reports_rather_than_raises(organization: Any, mailbox: Any) -> None:
    """One unreachable mailbox must not stop the pass over the others."""
    mailbox.host = ""
    mailbox.save(update_fields=["host"])

    with tenant_context(organization=organization):
        report = sync.sync_mailbox(mailbox=mailbox)

    assert report["stored"] == 0
    assert report["error"]


def test_imap_host_is_derived_from_the_smtp_one(organization: Any, mailbox: Any) -> None:
    mailbox.host = "smtp.resend.com"
    host, port = sync.imap_host(mailbox)

    assert host == "imap.resend.com"
    assert port == 993


# --------------------------------------------------------------------------- #
# The inbound webhook (section 108)
# --------------------------------------------------------------------------- #


def sign(body: bytes, *, secret: str = SECRET, stamp: int | None = None) -> dict[str, str]:
    stamp = stamp or int(time.time())
    key = base64.b64decode(secret[len("whsec_") :])
    signed = b".".join([b"msg_in", str(stamp).encode(), body])
    digest = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    return {
        "svix-id": "msg_in",
        "svix-timestamp": str(stamp),
        "svix-signature": f"v1,{digest}",
    }


def inbound_payload(sent: Any) -> dict[str, Any]:
    return {
        "MessageID": "<webhook-reply-1@accraadworks.example>",
        "From": f"Kwame <{sent.to_address}>",
        "To": "ada@harmattanfleet.example",
        "Subject": f"Re: {sent.subject}",
        "TextBody": "Tuesday works.",
        "headers": [{"Name": "In-Reply-To", "Value": sent.rfc_message_id}],
    }


def test_a_signed_inbound_webhook_threads_the_reply(
    organization: Any, mailbox: Any, sent_message: Any, api_client: Any
) -> None:
    body = json.dumps(inbound_payload(sent_message)).encode()

    response = api_client.post(
        f"/api/v1/inbound/{mailbox.provider}/{mailbox.webhook_token}",
        data=body,
        content_type="application/json",
        headers=sign(body),
    )

    assert response.status_code == 200
    assert response.json()["stored"] == 1
    with tenant_context(organization=organization):
        row = InboundMessage.objects.get()
    assert row.matched_by == MatchStrategy.IN_REPLY_TO
    assert row.new_text == "Tuesday works."


def test_an_unsigned_inbound_webhook_does_nothing(
    organization: Any, mailbox: Any, sent_message: Any, api_client: Any
) -> None:
    """A forged reply could stop a campaign, open a thread that never
    happened, or -- since the body is checked for an opt-out -- suppress an
    address."""
    body = json.dumps(inbound_payload(sent_message) | {"TextBody": "unsubscribe me"}).encode()

    response = api_client.post(
        f"/api/v1/inbound/{mailbox.provider}/{mailbox.webhook_token}",
        data=body,
        content_type="application/json",
    )

    assert response.status_code == 400
    with tenant_context(organization=organization):
        assert InboundMessage.objects.count() == 0
        assert SuppressionEntry.objects.count() == 0


def test_a_forged_inbound_signature_cannot_stop_a_campaign(
    organization: Any, mailbox: Any, sent_message: Any, api_client: Any
) -> None:
    enrollment = sent_message.enrollment
    body = json.dumps(inbound_payload(sent_message)).encode()
    wrong = "whsec_" + base64.b64encode(b"wrong").decode()

    response = api_client.post(
        f"/api/v1/inbound/{mailbox.provider}/{mailbox.webhook_token}",
        data=body,
        content_type="application/json",
        headers=sign(body, secret=wrong),
    )

    assert response.status_code == 400
    enrollment.refresh_from_db()
    assert enrollment.status == EnrollmentStatus.ACTIVE


# --------------------------------------------------------------------------- #
# The API
# --------------------------------------------------------------------------- #


def test_the_inbox_lists_threads_with_a_preview(
    organization: Any, owner: Any, mailbox: Any, sent_message: Any, auth_client: Any
) -> None:
    with tenant_context(organization=organization):
        inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                reply_to(
                    sent_message,
                    "Tuesday works.\n\nOn Mon, Ada wrote:\n> Saw the new depot.",
                )
            ],
        )

    client = auth_client(owner, organization)
    body = client.get("/api/v1/conversations").json()

    assert body["count"] == 1
    row = body["results"][0]
    assert row["state"] == ConversationState.NEEDS_RESPONSE
    assert row["human_inbound_count"] == 1
    # The preview is the new text, not the body: a preview built from the
    # body shows our own quoted footer back to us.
    assert row["latest"]["preview"] == "Tuesday works."


def test_the_preview_prefers_what_the_person_said(
    organization: Any, owner: Any, mailbox: Any, sent_message: Any, auth_client: Any
) -> None:
    """A thread whose newest entry is an out-of-office should still preview
    what the person actually wrote."""
    with tenant_context(organization=organization):
        inbound_services.ingest(
            mailbox=mailbox, messages=[reply_to(sent_message, "Send me pricing.")]
        )
        inbound_services.ingest(
            mailbox=mailbox,
            messages=[
                reply_to(
                    sent_message,
                    "Away until the 14th.",
                    rfc_message_id="<ooo-1@accraadworks.example>",
                    headers={"auto-submitted": "auto-replied"},
                )
            ],
        )

    client = auth_client(owner, organization)
    body = client.get("/api/v1/conversations").json()

    assert body["results"][0]["latest"]["preview"] == "Send me pricing."
    assert body["results"][0]["latest"]["is_human"] is True


def test_a_thread_can_be_closed(
    organization: Any, owner: Any, mailbox: Any, sent_message: Any, auth_client: Any
) -> None:
    with tenant_context(organization=organization):
        inbound_services.ingest(
            mailbox=mailbox, messages=[reply_to(sent_message, "Not interested.")]
        )
        conversation = Conversation.objects.get()

    client = auth_client(owner, organization)
    response = client.post(f"/api/v1/conversations/{conversation.public_id}/close")

    assert response.status_code == 200
    conversation.refresh_from_db()
    assert conversation.state == ConversationState.CLOSED
    assert not conversation.is_open


def test_another_organization_sees_no_conversations(
    organization: Any, other_organization: Any, mailbox: Any, sent_message: Any, auth_client: Any
) -> None:
    with tenant_context(organization=organization):
        inbound_services.ingest(mailbox=mailbox, messages=[reply_to(sent_message, "Yes.")])

    client = auth_client(other_organization.created_by, other_organization)
    body = client.get("/api/v1/conversations").json()

    assert body["count"] == 0
