"""Provider delivery events (PRD sections 39, 63, 64 and 108).

**This endpoint can suppress any email address a customer holds.** A forged
complaint removes a real prospect permanently -- ``COMPLAINED`` is in
``PERMANENT_REASONS`` -- silently, and from a public URL. So the first and
largest section here is spoofing, and the bar is that no unsigned or
badly-signed request has any effect whatsoever.

The second theme is **idempotency**. Every provider retries anything that is
not a 2xx and several deliver the same event twice in normal operation. A
double-counted bounce inflates a figure that decides whether sending pauses;
a double-counted complaint does so against a threshold of 0.3%. The guarantee
is a database constraint plus an ``applied_at`` stamp, and those cover two
different failures: the provider sending again, and us crashing halfway.

The third is the **hard/soft distinction**. A permanent bounce means an
address is dead and suppressing it protects the domain. A full mailbox on
Tuesday is not a reason to lose a prospect forever, so an unclear bounce
defaults to soft -- a wrong soft costs a retry, a wrong hard costs a buyer.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Callable
from datetime import time as clock
from typing import Any

import pytest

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
from apps.messaging import events as event_services
from apps.messaging import webhooks
from apps.messaging.event_models import BounceKind, EventType, MessageEvent
from apps.messaging.models import MailboxConnection, MailboxProvider, MailboxStatus

pytestmark = pytest.mark.django_db

SECRET = "whsec_" + base64.b64encode(b"a-real-looking-signing-secret").decode()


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
        connection.set_secret("re_sending_key")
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
                full_name="A Buyer",
                country="NG",
            )
            return person

    return _make


def resend_payload(
    event: str = "email.bounced",
    *,
    to: str = "buyer@prospect.example",
    email_id: str = "prov-1",
    bounce_type: str = "Permanent",
) -> dict[str, Any]:
    return {
        "type": event,
        "created_at": "2026-10-11T09:00:00Z",
        "data": {
            "email_id": email_id,
            "to": [to],
            "subject": "Your depot",
            "bounce": {"type": bounce_type, "message": "550 mailbox unavailable"},
        },
    }


def sign_resend(body: bytes, *, secret: str = SECRET, stamp: int | None = None) -> dict[str, str]:
    """A genuine Svix signature, built the way Resend builds one."""
    stamp = stamp or int(time.time())
    key = base64.b64decode(secret[len("whsec_") :])
    signed = b".".join([b"msg_1", str(stamp).encode(), body])
    digest = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    return {
        "svix-id": "msg_1",
        "svix-timestamp": str(stamp),
        "svix-signature": f"v1,{digest}",
    }


def url_for(mailbox: Any) -> str:
    return f"/api/v1/webhooks/{mailbox.provider}/{mailbox.webhook_token}"


# --------------------------------------------------------------------------- #
# Spoofing (section 108)
# --------------------------------------------------------------------------- #


def test_a_genuine_signature_is_accepted(mailbox: Any, api_client: Any) -> None:
    body = json.dumps(resend_payload()).encode()

    response = api_client.post(
        url_for(mailbox),
        data=body,
        content_type="application/json",
        headers=sign_resend(body),
    )

    assert response.status_code == 200
    assert response.json()["stored"] == 1


def test_an_unsigned_request_does_nothing(organization: Any, mailbox: Any, api_client: Any) -> None:
    """The whole security of this endpoint. A forged complaint would suppress
    a real prospect permanently."""
    body = json.dumps(resend_payload("email.complained")).encode()

    response = api_client.post(url_for(mailbox), data=body, content_type="application/json")

    assert response.status_code == 400
    with tenant_context(organization=organization):
        assert MessageEvent.objects.count() == 0
        assert SuppressionEntry.objects.count() == 0


def test_a_forged_signature_does_nothing(organization: Any, mailbox: Any, api_client: Any) -> None:
    body = json.dumps(resend_payload("email.complained")).encode()
    headers = sign_resend(body, secret="whsec_" + base64.b64encode(b"wrong").decode())

    response = api_client.post(
        url_for(mailbox), data=body, content_type="application/json", headers=headers
    )

    assert response.status_code == 400
    with tenant_context(organization=organization):
        assert SuppressionEntry.objects.count() == 0


def test_a_tampered_body_fails_its_own_signature(
    organization: Any, mailbox: Any, api_client: Any
) -> None:
    """The signature covers the body, so swapping the recipient after signing
    must not pass -- otherwise anybody who captured one event could suppress
    any address."""
    original = json.dumps(resend_payload("email.complained")).encode()
    headers = sign_resend(original)
    tampered = json.dumps(
        resend_payload("email.complained", to="someone.else@prospect.example")
    ).encode()

    response = api_client.post(
        url_for(mailbox), data=tampered, content_type="application/json", headers=headers
    )

    assert response.status_code == 400
    with tenant_context(organization=organization):
        assert SuppressionEntry.objects.count() == 0


def test_a_replayed_request_is_refused_on_age(mailbox: Any, api_client: Any) -> None:
    """A signature stays valid forever, so a captured request could be resent
    to re-apply its effect."""
    body = json.dumps(resend_payload()).encode()
    stale = int(time.time()) - int(webhooks.REPLAY_WINDOW.total_seconds()) - 60

    response = api_client.post(
        url_for(mailbox),
        data=body,
        content_type="application/json",
        headers=sign_resend(body, stamp=stale),
    )

    assert response.status_code == 400


def test_a_mailbox_with_no_secret_refuses_everything(
    organization: Any, mailbox: Any, api_client: Any
) -> None:
    """The rule with no exception: accepting unsigned events until signing is
    configured is a window in which a guessed URL suppresses addresses."""
    mailbox.webhook_secret_encrypted = ""
    mailbox.save(update_fields=["webhook_secret_encrypted"])
    body = json.dumps(resend_payload()).encode()

    response = api_client.post(
        url_for(mailbox),
        data=body,
        content_type="application/json",
        headers=sign_resend(body),
    )

    assert response.status_code == 400
    with tenant_context(organization=organization):
        assert MessageEvent.objects.count() == 0


def test_an_unknown_token_is_refused_identically(mailbox: Any, api_client: Any) -> None:
    """Same status and body as a bad signature, or this is an oracle for
    which tokens exist."""
    body = json.dumps(resend_payload()).encode()

    unknown = api_client.post(
        "/api/v1/webhooks/resend/not-a-real-token",
        data=body,
        content_type="application/json",
        headers=sign_resend(body),
    )
    bad_signature = api_client.post(url_for(mailbox), data=body, content_type="application/json")

    assert unknown.status_code == bad_signature.status_code == 400
    assert unknown.json() == bad_signature.json()


def test_a_token_from_the_wrong_provider_is_refused(mailbox: Any, api_client: Any) -> None:
    body = json.dumps(resend_payload()).encode()

    response = api_client.post(
        f"/api/v1/webhooks/mailgun/{mailbox.webhook_token}",
        data=body,
        content_type="application/json",
        headers=sign_resend(body),
    )

    assert response.status_code == 400


def test_an_oversized_payload_is_refused_unread() -> None:
    with pytest.raises(webhooks.WebhookRefused):
        webhooks.verify(
            provider=MailboxProvider.RESEND,
            body=b"x" * (webhooks.MAX_PAYLOAD_BYTES + 1),
            headers={},
            secret=SECRET,
        )


def test_ses_refuses_rather_than_accepting() -> None:
    """SNS signs with a certificate fetched from a URL in the payload, which
    is a signature scheme and an SSRF surface. Half-done it would look like
    verification."""
    with pytest.raises(webhooks.NotConfigured) as exc:
        webhooks.verify(provider=MailboxProvider.SES, body=b"{}", headers={}, secret="anything")

    assert "not implemented" in str(exc.value)


def test_each_mailbox_has_its_own_token(organization: Any, mailbox: Any) -> None:
    """A shared per-provider endpoint would receive every customer's events
    and share one signing secret across tenants."""
    with tenant_context(organization=organization):
        second = MailboxConnection(
            organization=organization,
            provider=MailboxProvider.RESEND,
            email_address="chidi@harmattanfleet.example",
            status=MailboxStatus.CONNECTED,
        )
        second.set_secret("another")
        second.save()

    assert mailbox.webhook_token
    assert second.webhook_token != mailbox.webhook_token
    assert len(mailbox.webhook_token) >= 24


def test_the_webhook_secret_is_encrypted_at_rest(organization: Any, mailbox: Any) -> None:
    from apps.common.encryption import is_encrypted

    stored = MailboxConnection.all_objects.filter(pk=mailbox.pk).values_list(
        "webhook_secret_encrypted", flat=True
    )[0]

    assert is_encrypted(stored)
    assert SECRET not in stored
    assert mailbox.get_webhook_secret() == SECRET


# --------------------------------------------------------------------------- #
# Idempotency
# --------------------------------------------------------------------------- #


def test_the_same_event_twice_is_stored_once(
    organization: Any, mailbox: Any, api_client: Any
) -> None:
    """Providers retry anything that is not a 2xx. Double-counting a bounce
    inflates a figure that decides whether sending pauses."""
    body = json.dumps(resend_payload()).encode()
    headers = sign_resend(body)

    first = api_client.post(
        url_for(mailbox), data=body, content_type="application/json", headers=headers
    )
    second = api_client.post(
        url_for(mailbox), data=body, content_type="application/json", headers=headers
    )

    assert first.json()["stored"] == 1
    assert second.json()["stored"] == 0
    assert second.json()["duplicates"] == 1
    # And a duplicate is a 200, or the provider retries it forever.
    assert second.status_code == 200
    with tenant_context(organization=organization):
        assert MessageEvent.objects.count() == 1


def test_a_duplicate_does_not_move_the_counters(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    make_person("buyer@prospect.example")
    inbound = webhooks.normalise(provider=MailboxProvider.RESEND, payload=resend_payload())

    with tenant_context(organization=organization):
        event_services.ingest(mailbox=mailbox, events=inbound)
        event_services.ingest(mailbox=mailbox, events=inbound)

    mailbox.refresh_from_db()
    assert mailbox.bounced_total == 1


def test_an_event_with_no_provider_id_is_still_deduplicated(
    organization: Any, mailbox: Any
) -> None:
    """Postmark's delivery events carry no id, so without a content
    fingerprint a retry would be indistinguishable from a second bounce."""
    payload = {
        "RecordType": "Bounce",
        "Type": "HardBounce",
        "Email": "buyer@prospect.example",
        "BouncedAt": "2026-10-11T09:00:00Z",
        "Description": "The address does not exist",
    }
    inbound = webhooks.normalise(provider=MailboxProvider.POSTMARK, payload=payload)
    assert inbound[0].provider_event_id == ""

    with tenant_context(organization=organization):
        event_services.ingest(mailbox=mailbox, events=inbound, provider=MailboxProvider.POSTMARK)
        report = event_services.ingest(
            mailbox=mailbox, events=inbound, provider=MailboxProvider.POSTMARK
        )

    assert report.duplicates == 1
    with tenant_context(organization=organization):
        assert MessageEvent.objects.count() == 1


def test_effects_are_applied_once_even_if_ingestion_is_retried(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    """``applied_at`` guards the other failure: not the provider sending
    again, but us crashing after storing and before acting."""
    make_person("buyer@prospect.example")
    inbound = webhooks.normalise(
        provider=MailboxProvider.RESEND, payload=resend_payload("email.complained")
    )

    with tenant_context(organization=organization):
        event_services.ingest(mailbox=mailbox, events=inbound)
        event = MessageEvent.objects.get()

        again = event_services.apply_effects(event)

    assert again == [], "a second application must do nothing"
    with tenant_context(organization=organization):
        entries = SuppressionEntry.objects.filter(value_hash=address_hash("buyer@prospect.example"))
        assert entries.count() == 1


def test_one_bad_event_does_not_lose_the_batch(organization: Any, mailbox: Any) -> None:
    """SendGrid posts arrays. The ones that succeeded have to be durable
    before a later failure, because the provider retries the whole batch."""
    payload = [
        {
            "event": "bounce",
            "email": "one@prospect.example",
            "timestamp": 1760000000,
            "sg_event_id": "evt-1",
            "type": "blocked",
        },
        {"event": "not-a-real-event", "email": "two@prospect.example"},
        {
            "event": "spamreport",
            "email": "three@prospect.example",
            "timestamp": 1760000001,
            "sg_event_id": "evt-3",
        },
    ]
    inbound = webhooks.normalise(provider=MailboxProvider.SENDGRID, payload=payload)

    with tenant_context(organization=organization):
        report = event_services.ingest(
            mailbox=mailbox, events=inbound, provider=MailboxProvider.SENDGRID
        )

    assert report.stored == 2
    assert len(inbound) == 2, "the unknown event type was dropped on the way in"


# --------------------------------------------------------------------------- #
# Hard, soft and blocked
# --------------------------------------------------------------------------- #


def test_a_hard_bounce_suppresses_the_address(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    """Sending to a known-dead address is how a sending domain loses its
    reputation."""
    person = make_person("buyer@prospect.example")
    inbound = webhooks.normalise(
        provider=MailboxProvider.RESEND, payload=resend_payload(bounce_type="Permanent")
    )

    with tenant_context(organization=organization):
        report = event_services.ingest(mailbox=mailbox, events=inbound)

        entry = SuppressionEntry.objects.get(value_hash=address_hash(person.email))
        assert entry.reason == SuppressionReason.BOUNCED
    assert report.suppressed == [person.email]


def test_a_soft_bounce_suppresses_nobody(organization: Any, mailbox: Any, make_person: Any) -> None:
    """A full mailbox on Tuesday is not a reason to lose a prospect forever."""
    person = make_person("buyer@prospect.example")
    inbound = webhooks.normalise(
        provider=MailboxProvider.RESEND, payload=resend_payload(bounce_type="Transient")
    )

    with tenant_context(organization=organization):
        report = event_services.ingest(mailbox=mailbox, events=inbound)

        assert SuppressionEntry.objects.count() == 0
        event = MessageEvent.objects.get()
    assert event.bounce_kind == BounceKind.SOFT
    assert report.suppressed == []
    person.refresh_from_db()
    assert person.email_status != "bounced"


def test_an_unclear_bounce_is_treated_as_soft(organization: Any, mailbox: Any) -> None:
    """The safe direction: a wrong soft costs a retry, a wrong hard costs a
    buyer who can never be contacted again."""
    inbound = webhooks.normalise(
        provider=MailboxProvider.RESEND,
        payload=resend_payload(bounce_type="something nobody documented"),
    )

    assert inbound[0].bounce_kind == BounceKind.UNKNOWN
    with tenant_context(organization=organization):
        event_services.ingest(mailbox=mailbox, events=inbound)
        assert SuppressionEntry.objects.count() == 0


def test_a_reputation_block_is_not_the_recipients_fault(organization: Any, mailbox: Any) -> None:
    """The receiving server refused us, not the address. Recorded, counted,
    and the person is not suppressed for it."""
    inbound = webhooks.normalise(
        provider=MailboxProvider.RESEND,
        payload=resend_payload(bounce_type="Blocked due to reputation"),
    )

    with tenant_context(organization=organization):
        event_services.ingest(mailbox=mailbox, events=inbound)
        event = MessageEvent.objects.get()

        assert event.bounce_kind == BounceKind.BLOCKED
        assert SuppressionEntry.objects.count() == 0


def test_a_complaint_always_suppresses(organization: Any, mailbox: Any, make_person: Any) -> None:
    """Section 63 treats a request to be left alone as a compliance matter
    however it was expressed, and the spam button expresses it."""
    person = make_person("buyer@prospect.example")
    inbound = webhooks.normalise(
        provider=MailboxProvider.RESEND, payload=resend_payload("email.complained")
    )

    with tenant_context(organization=organization):
        event_services.ingest(mailbox=mailbox, events=inbound)

        entry = SuppressionEntry.objects.get(value_hash=address_hash(person.email))
        assert entry.reason == SuppressionReason.COMPLAINED

    person.refresh_from_db()
    assert person.email_status == "unsubscribed"


def test_a_suppressed_recipient_cannot_be_sent_to_again(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    """The point of the whole path: the guard from 3.1 now sees what the
    provider told us."""
    from apps.compliance.guard import Suppressed, assert_sendable

    person = make_person("buyer@prospect.example")
    inbound = webhooks.normalise(
        provider=MailboxProvider.RESEND, payload=resend_payload("email.complained")
    )

    with tenant_context(organization=organization):
        event_services.ingest(mailbox=mailbox, events=inbound)

        with pytest.raises(Suppressed):
            assert_sendable(organization=organization, address=person.email, channel="email")


def test_a_bounce_ends_the_enrolment(organization: Any, mailbox: Any, make_person: Any) -> None:
    """Otherwise the rest of the sequence is blocked one message at a time,
    which is the same outcome reached expensively."""
    person = make_person("buyer@prospect.example")
    with tenant_context(organization=organization):
        campaign = Campaign.objects.create(
            organization=organization,
            name="Bounce test",
            approval_mode=ApprovalMode.AUTOMATIC,
            personalize_mode=PersonalizeMode.NONE,
        )
        campaign.mailboxes.add(mailbox)
        services.add_step(campaign=campaign, subject="Hello", body="A message.")
        enrollment = services.enroll(campaign=campaign, people=[person]).enrolled[0]
        services.launch(campaign=campaign)

        message = Message.all_objects.get(campaign=campaign)
        scheduler.send_one(message, now=message.scheduled_for, provider=_Recorder())
        message.refresh_from_db()

        inbound = webhooks.normalise(
            provider=MailboxProvider.RESEND,
            payload=resend_payload(email_id=message.provider_message_id),
        )
        event_services.ingest(mailbox=mailbox, events=inbound)

    enrollment.refresh_from_db()
    assert enrollment.status == EnrollmentStatus.BOUNCED


class _Recorder:
    def verify(self, mailbox: Any) -> None:
        pass

    def send(self, **kwargs: Any) -> str:
        return "prov-1"


# --------------------------------------------------------------------------- #
# Attribution and reputation
# --------------------------------------------------------------------------- #


def test_an_event_for_an_unknown_message_is_still_acted_on(
    organization: Any, mailbox: Any, make_person: Any
) -> None:
    """A test send from the provider's dashboard, or a message from before
    this platform. A hard bounce is a fact about an address either way."""
    person = make_person("buyer@prospect.example")
    inbound = webhooks.normalise(
        provider=MailboxProvider.RESEND, payload=resend_payload(email_id="never-seen")
    )

    with tenant_context(organization=organization):
        report = event_services.ingest(mailbox=mailbox, events=inbound)
        event = MessageEvent.objects.get()

        assert event.message is None
        assert event.person_id == person.pk
        assert SuppressionEntry.objects.count() == 1
    assert report.unmatched == 1


def test_the_counters_are_counted_not_incremented(organization: Any, mailbox: Any) -> None:
    """A count is right by construction; an incremented column cannot be
    repaired without somebody deciding what it should have been."""
    payload = [
        {
            "event": "bounce",
            "email": f"p{index}@prospect.example",
            "timestamp": 1760000000 + index,
            "sg_event_id": f"evt-{index}",
            "type": "permanent",
        }
        for index in range(3)
    ]
    inbound = webhooks.normalise(provider=MailboxProvider.SENDGRID, payload=payload)

    with tenant_context(organization=organization):
        event_services.ingest(mailbox=mailbox, events=inbound, provider=MailboxProvider.SENDGRID)
        # Wipe a counter the way a bug would, then recount.
        MailboxConnection.all_objects.filter(pk=mailbox.pk).update(bounced_total=99)
        event_services.recount(mailbox)

    mailbox.refresh_from_db()
    assert mailbox.bounced_total == 3


def test_one_address_bouncing_repeatedly_counts_once(organization: Any, mailbox: Any) -> None:
    """Counting it three times would make a small clean list look bought."""
    payload = [
        {
            "event": "bounce",
            "email": "same@prospect.example",
            "timestamp": 1760000000 + index,
            "sg_event_id": f"evt-{index}",
            "type": "permanent",
        }
        for index in range(3)
    ]
    inbound = webhooks.normalise(provider=MailboxProvider.SENDGRID, payload=payload)

    with tenant_context(organization=organization):
        event_services.ingest(mailbox=mailbox, events=inbound, provider=MailboxProvider.SENDGRID)

    mailbox.refresh_from_db()
    assert mailbox.bounced_total == 1


def test_a_deferral_is_not_counted_against_reputation(organization: Any, mailbox: Any) -> None:
    """A greylisted message usually arrives on the retry. Counting it would
    make a healthy mailbox look broken."""
    inbound = webhooks.normalise(
        provider=MailboxProvider.RESEND, payload=resend_payload("email.delivery_delayed")
    )

    with tenant_context(organization=organization):
        event_services.ingest(mailbox=mailbox, events=inbound)

    mailbox.refresh_from_db()
    assert mailbox.bounced_total == 0
    with tenant_context(organization=organization):
        assert MessageEvent.objects.get().event_type == EventType.DEFERRED


def test_the_reputation_summary_stays_quiet_on_small_numbers(
    organization: Any, mailbox: Any
) -> None:
    """One bounce in three is not a 33% bounce rate, and a warning on that
    noise is a warning somebody learns to ignore."""
    inbound = webhooks.normalise(provider=MailboxProvider.RESEND, payload=resend_payload())

    with tenant_context(organization=organization):
        event_services.ingest(mailbox=mailbox, events=inbound)
        summary = event_services.reputation(mailbox)

    assert summary["bounced"] == 1
    assert summary["warning"] == ""
    assert summary["hard_bounces"] == 1
    assert summary["last_event_at"] is not None


def test_opens_are_recorded_and_are_not_an_outcome(organization: Any, mailbox: Any) -> None:
    """Apple Mail pre-fetches images, so a recorded open may be a machine in
    a data centre. Section 8.8 allows opens as a diagnostic and forbids them
    as a headline, and ``OUTCOME_EVENTS`` keeps that in code."""
    from apps.messaging.event_models import OUTCOME_EVENTS, REPUTATION_EVENTS

    inbound = webhooks.normalise(
        provider=MailboxProvider.RESEND, payload=resend_payload("email.opened")
    )

    with tenant_context(organization=organization):
        event_services.ingest(mailbox=mailbox, events=inbound)
        event = MessageEvent.objects.get()

    assert event.event_type == EventType.OPENED
    assert EventType.OPENED not in OUTCOME_EVENTS
    assert EventType.OPENED not in REPUTATION_EVENTS
    assert not event.suppresses


def test_events_are_scoped_to_one_organization(
    organization: Any, other_organization: Any, mailbox: Any
) -> None:
    inbound = webhooks.normalise(provider=MailboxProvider.RESEND, payload=resend_payload())

    with tenant_context(organization=organization):
        event_services.ingest(mailbox=mailbox, events=inbound)

    with tenant_context(organization=other_organization):
        assert MessageEvent.objects.count() == 0


# --------------------------------------------------------------------------- #
# Normalising each provider
# --------------------------------------------------------------------------- #


def test_mailgun_temporary_failures_become_deferrals(organization: Any) -> None:
    """Mailgun reports a soft bounce as ``failed`` with a severity, and
    treating that as a bounce would suppress people for greylisting."""
    payload = {
        "event-data": {
            "event": "failed",
            "severity": "temporary",
            "recipient": "buyer@prospect.example",
            "timestamp": 1760000000,
            "id": "mg-1",
            "delivery-status": {"message": "mailbox full"},
        }
    }

    inbound = webhooks.normalise(provider=MailboxProvider.MAILGUN, payload=payload)

    assert inbound[0].event_type == EventType.DEFERRED


def test_mailgun_permanent_failures_become_bounces(organization: Any) -> None:
    payload = {
        "event-data": {
            "event": "failed",
            "severity": "permanent",
            "recipient": "buyer@prospect.example",
            "timestamp": 1760000000,
            "id": "mg-2",
            "delivery-status": {"message": "550 no such user"},
        }
    }

    inbound = webhooks.normalise(provider=MailboxProvider.MAILGUN, payload=payload)

    assert inbound[0].event_type == EventType.BOUNCED
    assert inbound[0].bounce_kind == BounceKind.HARD


def test_postmark_bounce_types_decide_permanence(organization: Any) -> None:
    hard = webhooks.normalise(
        provider=MailboxProvider.POSTMARK,
        payload={
            "RecordType": "Bounce",
            "Type": "HardBounce",
            "Email": "a@prospect.example",
            "BouncedAt": "2026-10-11T09:00:00Z",
        },
    )
    soft = webhooks.normalise(
        provider=MailboxProvider.POSTMARK,
        payload={
            "RecordType": "Bounce",
            "Type": "SoftBounce",
            "Email": "b@prospect.example",
            "BouncedAt": "2026-10-11T09:00:00Z",
        },
    )

    assert hard[0].bounce_kind == BounceKind.HARD
    assert soft[0].bounce_kind == BounceKind.SOFT


def test_an_unknown_event_type_is_ignored_not_an_error(
    organization: Any, mailbox: Any, api_client: Any
) -> None:
    """A provider adding a feature is not a failure, and answering with an
    error would make it retry forever."""
    body = json.dumps({"type": "email.something_new", "data": {}}).encode()

    response = api_client.post(
        url_for(mailbox),
        data=body,
        content_type="application/json",
        headers=sign_resend(body),
    )

    assert response.status_code == 200
    assert response.json()["ignored"] == 1


def test_an_unreadable_timestamp_does_not_lose_the_event(organization: Any) -> None:
    """Discarding a real bounce over a date format would be the wrong
    trade."""
    payload = resend_payload()
    payload["created_at"] = "not a date"

    inbound = webhooks.normalise(provider=MailboxProvider.RESEND, payload=payload)

    assert len(inbound) == 1
    assert inbound[0].occurred_at is not None


def test_a_batch_with_several_recipients_becomes_several_events(
    organization: Any,
) -> None:
    payload = resend_payload()
    payload["data"]["to"] = ["one@prospect.example", "two@prospect.example"]

    inbound = webhooks.normalise(provider=MailboxProvider.RESEND, payload=payload)

    assert [event.recipient for event in inbound] == [
        "one@prospect.example",
        "two@prospect.example",
    ]


# --------------------------------------------------------------------------- #
# Configuring it (the API)
# --------------------------------------------------------------------------- #


def test_the_mailbox_api_returns_the_webhook_url_and_not_the_secret(
    organization: Any, owner: Any, mailbox: Any, auth_client: Any
) -> None:
    """The customer pastes the URL into the provider's console, so the URL is
    returned. The secret is write-only for the same reason the sending
    credential is."""
    client = auth_client(owner, organization)

    body = client.get(f"/api/v1/messaging/mailboxes/{mailbox.public_id}").json()

    assert mailbox.webhook_token in body["webhook_url"]
    assert body["webhook_url"].startswith("http")
    assert body["has_webhook_secret"] is True
    assert "webhook_secret" not in body
    assert SECRET not in str(body)


def test_a_provider_without_webhook_support_has_no_url(
    organization: Any, owner: Any, auth_client: Any
) -> None:
    """Plain SMTP has no event webhooks, so an empty URL is the honest answer
    rather than one that would never receive anything."""
    with tenant_context(organization=organization):
        smtp = MailboxConnection(
            organization=organization,
            provider=MailboxProvider.SMTP,
            email_address="plain@harmattanfleet.example",
            status=MailboxStatus.CONNECTED,
        )
        smtp.set_secret("password")
        smtp.save()

    client = auth_client(owner, organization)
    body = client.get(f"/api/v1/messaging/mailboxes/{smtp.public_id}").json()

    assert body["webhook_url"] == ""


def test_the_webhook_secret_can_be_set_through_the_api(
    organization: Any, owner: Any, mailbox: Any, auth_client: Any
) -> None:
    client = auth_client(owner, organization)

    response = client.patch(
        f"/api/v1/messaging/mailboxes/{mailbox.public_id}",
        {"webhook_secret": "whsec_a_new_one"},
        format="json",
    )

    assert response.status_code == 200
    mailbox.refresh_from_db()
    assert mailbox.get_webhook_secret() == "whsec_a_new_one"


def test_changing_the_webhook_secret_does_not_disconnect_the_mailbox(
    organization: Any, owner: Any, mailbox: Any, auth_client: Any
) -> None:
    """Unlike the sending credential, this has nothing to do with whether the
    mailbox can send -- so resetting the status would be a false alarm."""
    client = auth_client(owner, organization)

    client.patch(
        f"/api/v1/messaging/mailboxes/{mailbox.public_id}",
        {"webhook_secret": "whsec_another"},
        format="json",
    )

    mailbox.refresh_from_db()
    assert mailbox.status == MailboxStatus.CONNECTED


def test_the_reputation_endpoint_reports_real_events(
    organization: Any, owner: Any, mailbox: Any, auth_client: Any
) -> None:
    inbound = webhooks.normalise(provider=MailboxProvider.RESEND, payload=resend_payload())
    with tenant_context(organization=organization):
        event_services.ingest(mailbox=mailbox, events=inbound)

    client = auth_client(owner, organization)
    body = client.get(f"/api/v1/messaging/mailboxes/{mailbox.public_id}/reputation").json()

    assert body["bounced"] == 1
    assert body["hard_bounces"] == 1
    assert body["warning"] == "", "silent below fifty sent"
    assert body["recent"][0]["recipient"] == "buyer@prospect.example"
    assert "550 mailbox unavailable" in body["recent"][0]["detail"]
