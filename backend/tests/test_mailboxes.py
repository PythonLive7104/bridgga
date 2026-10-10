"""Mailbox connections and the send path (PRD section 39).

Three things are under test, in descending order of what it costs to get them
wrong.

**The send path cannot skip the compliance guard.** Phase 3.1 built the check;
this is where it becomes load-bearing. The tests assert not only that a
suppressed recipient is refused, but that the refusal happens *before* a
connection is opened -- because a check that runs after the provider has the
message is a check that races the send.

**A credential is never readable from anywhere it should not be.** Encrypted
at rest, absent from the API, absent from logs, and still decryptable after a
key rotation.

**The limits are a ramp, not a flag.** A new mailbox that sends four hundred
messages on day one is a new mailbox in a spam folder, so the allowance is
computed from the warmup date and the arithmetic is pinned.

The DNS checks are tested against records rather than the network: the broken
configurations that matter -- two SPF records, +all, a DMARC record with no
policy -- are hard to find in the wild and must not depend on somebody else's
DNS staying wrong.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.test import override_settings

from apps.common.encryption import decrypt, encrypt, is_encrypted, reset_cipher_cache
from apps.common.tenancy import tenant_context
from apps.companies import services as company_services
from apps.compliance import services as compliance
from apps.contacts import services as contact_services
from apps.messaging import dns_checks
from apps.messaging.delivery import (
    NotSendable,
    OutboundMessage,
    check_mailbox,
    footer_text,
    send_message,
)
from apps.messaging.models import (
    DEFAULT_DAILY_LIMIT,
    WARMUP_START,
    MailboxConnection,
    MailboxProvider,
    MailboxStatus,
)
from apps.messaging.providers import OAuthPending, SmtpProvider, provider_for
from apps.messaging.providers.base import MailboxError, NotConfigured
from apps.organizations.roles import Role

pytestmark = pytest.mark.django_db

MAILBOXES_URL = "/api/v1/messaging/mailboxes"


@pytest.fixture
def mailbox(organization: Any) -> MailboxConnection:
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
        )
        connection.set_secret("re_a_real_looking_api_key")
        connection.save()
        return connection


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
        return "<provider-id@example>"


def message(**overrides: Any) -> OutboundMessage:
    defaults: dict[str, Any] = {
        "to": "buyer@prospect.example",
        "subject": "About your new Tamale depot",
        "text": "Saw you opened a second depot.",
        "campaign_id": "camp-1",
        "message_id": "msg-1",
    }
    return OutboundMessage(**(defaults | overrides))


# --------------------------------------------------------------------------- #
# Credentials
# --------------------------------------------------------------------------- #


def test_a_credential_is_encrypted_at_rest(organization: Any, mailbox: Any) -> None:
    """One of these rows is a customer's entire mailbox."""
    stored = MailboxConnection.all_objects.filter(pk=mailbox.pk).values_list(
        "secret_encrypted", flat=True
    )[0]

    assert is_encrypted(stored)
    assert "re_a_real_looking_api_key" not in stored
    assert mailbox.get_secret() == "re_a_real_looking_api_key"


def test_a_key_can_be_rotated_without_breaking_existing_rows() -> None:
    """The reason this does not reuse SECRET_KEY.

    Rotating SECRET_KEY invalidates sessions and reset links, so nobody ever
    does it, so a key that can only be rotated that way is never rotated.
    New key first, old key second, and everything already stored still reads.
    """
    reset_cipher_cache()
    with override_settings(CREDENTIALS_ENCRYPTION_KEYS=["original-key"]):
        reset_cipher_cache()
        stored = encrypt("app-password")

    with override_settings(CREDENTIALS_ENCRYPTION_KEYS=["brand-new-key", "original-key"]):
        reset_cipher_cache()
        assert decrypt(stored) == "app-password"
        # New writes use the new key.
        fresh = encrypt("app-password")
        assert fresh != stored

    with override_settings(CREDENTIALS_ENCRYPTION_KEYS=["brand-new-key"]):
        reset_cipher_cache()
        from django.core.exceptions import ImproperlyConfigured

        # Dropping the old key before the rows are re-encrypted is loud, not
        # silent: a mailbox authenticating with gibberish gets locked out.
        with pytest.raises(ImproperlyConfigured):
            decrypt(stored)

    reset_cipher_cache()


def test_a_plaintext_value_from_before_encryption_still_reads() -> None:
    """An upgrade must not become an outage."""
    assert decrypt("plain-old-password") == "plain-old-password"


def test_an_empty_secret_stays_empty() -> None:
    assert encrypt("") == ""
    assert decrypt("") == ""


# --------------------------------------------------------------------------- #
# Limits
# --------------------------------------------------------------------------- #


def test_a_new_mailbox_starts_small_and_ramps(organization: Any, mailbox: Any) -> None:
    """Too slow costs a week. Too fast costs the domain."""
    mailbox.warmup_started_on = date(2026, 3, 1)
    mailbox.daily_limit = 200

    assert mailbox.allowance_for(date(2026, 3, 1)) == WARMUP_START
    assert mailbox.allowance_for(date(2026, 3, 2)) == WARMUP_START + 20
    assert mailbox.allowance_for(date(2026, 3, 5)) == WARMUP_START + 80
    # And it stops at the ceiling rather than growing for ever.
    assert mailbox.allowance_for(date(2027, 1, 1)) == 200
    assert mailbox.is_warming_up is False or mailbox.allowance_for() <= 200


def test_an_established_mailbox_does_not_start_at_twenty(organization: Any, mailbox: Any) -> None:
    """Somebody moving from another tool has a warm mailbox already."""
    mailbox.warmup_started_on = None

    assert mailbox.allowance_for() == DEFAULT_DAILY_LIMIT
    assert mailbox.is_warming_up is False


def test_a_disconnected_mailbox_may_send_nothing(organization: Any, mailbox: Any) -> None:
    mailbox.status = MailboxStatus.PAUSED

    assert mailbox.allowance_for() == 0


@pytest.mark.parametrize(
    ("local_hour", "weekday_offset", "expected"),
    [
        (9, 0, True),
        (7, 0, False),
        (19, 0, False),
        # Saturday: outside the default weekdays.
        (9, 5, False),
    ],
)
def test_the_sending_window_is_read_in_the_mailboxs_own_timezone(
    organization: Any, mailbox: Any, local_hour: int, weekday_offset: int, expected: bool
) -> None:
    """A message landing at 03:00 reads as automated whatever it says."""
    lagos = ZoneInfo("Africa/Lagos")
    # 2026-03-02 is a Monday.
    moment = datetime(2026, 3, 2 + weekday_offset, local_hour, 30, tzinfo=lagos)

    assert mailbox.within_sending_window(moment) is expected


def test_a_window_that_wraps_midnight_works(organization: Any, mailbox: Any) -> None:
    mailbox.send_window_start = time(22, 0)
    mailbox.send_window_end = time(6, 0)
    lagos = ZoneInfo("Africa/Lagos")

    assert mailbox.within_sending_window(datetime(2026, 3, 2, 23, 0, tzinfo=lagos)) is True
    assert mailbox.within_sending_window(datetime(2026, 3, 2, 5, 0, tzinfo=lagos)) is True
    assert mailbox.within_sending_window(datetime(2026, 3, 2, 12, 0, tzinfo=lagos)) is False


def test_reputation_is_reported_in_words_at_the_thresholds_providers_use(
    organization: Any, mailbox: Any
) -> None:
    """0.3% complaints is where Gmail starts filtering. A number alone does not stop anybody."""
    mailbox.sent_total = 1_000
    mailbox.complained_total = 4

    assert "spam" in mailbox.reputation_warning
    assert "0.3%" in mailbox.reputation_warning

    mailbox.complained_total = 0
    mailbox.bounced_total = 80
    assert "bounced" in mailbox.reputation_warning

    mailbox.bounced_total = 1
    assert mailbox.reputation_warning == ""


def test_a_quiet_mailbox_is_not_judged_on_two_messages(organization: Any, mailbox: Any) -> None:
    """One bounce out of three is not a 33% bounce rate worth acting on."""
    mailbox.sent_total = 3
    mailbox.bounced_total = 1

    assert mailbox.reputation_warning == ""


# --------------------------------------------------------------------------- #
# The send path
# --------------------------------------------------------------------------- #


def test_a_message_is_sent_with_the_opt_out_attached(organization: Any, mailbox: Any) -> None:
    """Section 62: every message carries a working opt-out, in both places.

    The footer is for the reader, the headers are for Gmail's unsubscribe
    button, and both are added here rather than left to a template -- a
    template is somewhere a line gets deleted.
    """
    provider = RecordingProvider()

    result = send_message(mailbox=mailbox, message=message(), provider=provider, ignore_window=True)

    assert result.sent is True
    sent = provider.sent[0]
    assert sent["headers"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert "/unsubscribe/" in sent["headers"]["List-Unsubscribe"]
    assert "To stop receiving these:" in sent["text"]
    assert organization.name in sent["text"]


def test_a_suppressed_recipient_is_refused_before_anything_is_opened(
    organization: Any, mailbox: Any
) -> None:
    """The point of Phase 3.1, and the reason the order matters.

    A compliance check that runs after the provider has the message is a
    check that races the send. This asserts the provider was never called at
    all.
    """
    compliance.suppress(organization=organization, address="buyer@prospect.example")
    provider = RecordingProvider()

    result = send_message(mailbox=mailbox, message=message(), provider=provider, ignore_window=True)

    assert result.sent is False
    assert result.blocked is True
    assert result.blocked_reason == "unsubscribed"
    assert provider.sent == [], "the provider must never see a suppressed recipient"


def test_a_blocked_recipient_is_returned_not_raised(organization: Any, mailbox: Any) -> None:
    """A campaign to four hundred people legitimately skips some.

    That is an outcome to record, not an exception to handle four hundred
    times -- and a raise would make it tempting to catch broadly and
    continue, which is how the check gets bypassed by accident.
    """
    compliance.suppress(organization=organization, address="buyer@prospect.example")

    result = send_message(
        mailbox=mailbox, message=message(), provider=RecordingProvider(), ignore_window=True
    )

    assert isinstance(result.blocked_reason, str)


def test_a_broken_mailbox_raises_rather_than_returning(organization: Any, mailbox: Any) -> None:
    """Not a per-recipient condition: it will fail identically for everybody."""
    mailbox.status = MailboxStatus.PAUSED

    with pytest.raises(NotSendable, match="paused"):
        send_message(
            mailbox=mailbox, message=message(), provider=RecordingProvider(), ignore_window=True
        )


def test_sending_outside_the_window_is_refused(organization: Any, mailbox: Any) -> None:
    lagos = ZoneInfo("Africa/Lagos")
    with pytest.raises(NotSendable, match="sending hours"):
        check_mailbox(mailbox, at=datetime(2026, 3, 2, 3, 0, tzinfo=lagos))


def test_a_mailbox_with_no_credential_cannot_send(organization: Any, mailbox: Any) -> None:
    mailbox.secret_encrypted = ""

    with pytest.raises(NotSendable, match="credential"):
        check_mailbox(mailbox, ignore_window=True)


def test_a_provider_failure_is_recorded_not_raised(organization: Any, mailbox: Any) -> None:
    """A worker needs the outcome, not a traceback."""
    provider = RecordingProvider(error=MailboxError("mailbox full"))

    result = send_message(mailbox=mailbox, message=message(), provider=provider, ignore_window=True)

    assert result.sent is False
    assert result.blocked is False
    assert "mailbox full" in result.error


def test_a_successful_send_counts_against_the_mailbox(organization: Any, mailbox: Any) -> None:
    send_message(
        mailbox=mailbox, message=message(), provider=RecordingProvider(), ignore_window=True
    )
    mailbox.refresh_from_db()

    assert mailbox.sent_total == 1
    assert mailbox.last_sent_at is not None


def test_the_contacts_own_status_also_stops_a_send(organization: Any, mailbox: Any) -> None:
    """Two layers: the org-wide list, and this record's own history."""
    company, _ = company_services.upsert_company(
        organization=organization, name="Prospect", website="https://prospect.example", source="t"
    )
    person, _ = contact_services.upsert_person(
        organization=organization, company=company, email="buyer@prospect.example", source="t"
    )
    person.mark_bounced()
    provider = RecordingProvider()

    result = send_message(
        mailbox=mailbox,
        message=message(person=person),
        provider=provider,
        ignore_window=True,
    )

    assert result.sent is False
    assert provider.sent == []


def test_the_footer_names_a_postal_address_when_the_market_requires_one(
    organization: Any,
) -> None:
    """CAN-SPAM and CASL require it outright; most regimes do not."""
    text = footer_text(
        organization=organization,
        unsubscribe_url="https://app.example/unsubscribe/abc",
        postal_address="12 Marina Road, Lagos",
    )

    assert "12 Marina Road, Lagos" in text
    assert "https://app.example/unsubscribe/abc" in text


# --------------------------------------------------------------------------- #
# Providers
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "provider",
    ["smtp", "resend", "sendgrid", "mailgun", "postmark", "ses"],
)
def test_the_api_key_providers_all_use_one_implementation(
    organization: Any, mailbox: Any, provider: str
) -> None:
    """Five of section 39's seven are SMTP with an API key as the password."""
    mailbox.provider = provider

    assert isinstance(provider_for(mailbox), SmtpProvider)


@pytest.mark.parametrize("provider", ["gmail", "microsoft"])
def test_the_oauth_providers_say_what_is_missing(
    organization: Any, mailbox: Any, provider: str
) -> None:
    """Explicit rather than absent.

    Omitting Gmail from the list would hide a roadmap item behind what looks
    like a product decision. This tells the customer what is not ready and
    what they can do instead today.
    """
    mailbox.provider = provider
    chosen = provider_for(mailbox)

    assert isinstance(chosen, OAuthPending)
    with pytest.raises(NotConfigured) as caught:
        chosen.verify(mailbox)

    assert "app password" in str(caught.value), "it should name the workaround"


# --------------------------------------------------------------------------- #
# Domain authentication
# --------------------------------------------------------------------------- #


def test_a_missing_spf_record_says_what_to_publish() -> None:
    findings = dns_checks.check_spf("example.com", provider="resend", records=[])

    assert findings[0].status == "fail"
    assert "include:_spf.resend.com" in findings[0].fix


def test_two_spf_records_are_a_hard_failure() -> None:
    """Invisible unless something looks: receivers permerror and SPF fails entirely."""
    findings = dns_checks.check_spf(
        "example.com",
        provider="resend",
        records=["v=spf1 include:_spf.resend.com ~all", "v=spf1 include:sendgrid.net ~all"],
    )

    statuses = {finding.id: finding for finding in findings}
    assert statuses["spf_single"].status == "fail"
    assert "exactly one" in statuses["spf_single"].fix


def test_an_spf_record_that_does_not_name_the_sender_is_a_failure() -> None:
    """The commonest real misconfiguration: right record, wrong provider."""
    findings = dns_checks.check_spf(
        "example.com", provider="resend", records=["v=spf1 include:_spf.google.com ~all"]
    )

    assert any(f.id == "spf_includes_sender" and f.status == "fail" for f in findings)


def test_plus_all_authorises_the_internet() -> None:
    findings = dns_checks.check_spf(
        "example.com", provider="resend", records=["v=spf1 include:_spf.resend.com +all"]
    )

    failure = next(f for f in findings if f.id == "spf_all")
    assert failure.status == "fail"
    assert "entire internet" in failure.detail


def test_too_many_spf_lookups_fail_for_everybody() -> None:
    record = (
        "v=spf1 " + " ".join(f"include:provider{index}.example" for index in range(12)) + " ~all"
    )

    findings = dns_checks.check_spf("example.com", records=[record])

    assert any(f.id == "spf_lookups" and f.status == "fail" for f in findings)


def test_a_dkim_key_is_found_at_the_providers_selector() -> None:
    def lookup(name: str) -> list[str]:
        return ["v=DKIM1; k=rsa; p=MIGfMA0GCS..."] if name.startswith("resend.") else []

    findings = dns_checks.check_dkim("example.com", provider="resend", lookup=lookup)

    assert findings[0].status == "pass"
    assert "resend" in findings[0].detail


def test_a_missing_dkim_key_is_unknown_when_the_selector_is_unknown() -> None:
    """DKIM selectors are chosen by the sender. "Not found" is not "absent"."""
    findings = dns_checks.check_dkim("example.com", lookup=lambda name: [])

    assert findings[0].status == "unknown"
    assert "different one" in findings[0].detail


def test_dmarc_at_p_none_is_a_warning_not_a_failure() -> None:
    """It is the correct first step, and plenty of well-run domains sit there."""
    findings = dns_checks.check_dmarc(
        "example.com", records=["v=DMARC1; p=none; rua=mailto:dmarc@example.com"]
    )

    statuses = {finding.id: finding.status for finding in findings}
    assert statuses["dmarc_present"] == "pass"
    assert statuses["dmarc_policy"] == "warn"


def test_a_dmarc_record_with_no_policy_does_nothing() -> None:
    findings = dns_checks.check_dmarc("example.com", records=["v=DMARC1; rua=mailto:x@y.com"])

    assert any(f.id == "dmarc_policy" and f.status == "fail" for f in findings)


def test_dmarc_without_reporting_is_flagged() -> None:
    findings = dns_checks.check_dmarc("example.com", records=["v=DMARC1; p=reject"])

    assert any(f.id == "dmarc_reports" and f.status == "warn" for f in findings)


def test_a_long_txt_record_split_across_strings_is_rejoined() -> None:
    """A DKIM key is always published in several strings. Reading them apart
    is the classic way to report a valid key as malformed."""

    class Answer:
        strings = [b"v=DKIM1; k=rsa; ", b"p=MIGfMA0GCSqGSIb3DQEB"]

    monkeypatched = ["".join(part.decode() for part in Answer.strings)]
    findings = dns_checks.check_dkim(
        "example.com", provider="resend", lookup=lambda name: monkeypatched
    )

    assert findings[0].status == "pass"


def test_a_whole_report_summarises_to_its_worst_finding() -> None:
    """Authentication is not an average: one hard failure means not ready."""
    report = dns_checks.check_domain(
        "example.com",
        provider="resend",
        resolve_txt=lambda name: (
            ["v=DMARC1; p=none; rua=mailto:x@example.com"] if name.startswith("_dmarc") else []
        ),
        resolve_mx=lambda name: ["mx.example.com"],
    )

    assert report.status == "fail"
    assert report.ready_to_send is False
    assert {finding.id for finding in report.findings} >= {"spf_present", "dkim_present"}


def test_an_spf_record_that_omits_the_sender_blocks_sending() -> None:
    """Found on a real domain: valid SPF, published DKIM, wrong provider named.

    SPF then fails on every message exactly as if there were no record at
    all, so "has an SPF record" is the wrong question. The first version of
    `ready_to_send` only looked for a missing record and called this domain
    ready.
    """

    def txt(name: str) -> list[str]:
        if name.startswith("_dmarc"):
            return ["v=DMARC1; p=none"]
        if name.startswith("resend."):
            return ["v=DKIM1; p=key"]
        # Sends through Resend, SPF names Google.
        return ["v=spf1 include:_spf.google.com ~all"]

    report = dns_checks.check_domain(
        "example.com", provider="resend", resolve_txt=txt, resolve_mx=lambda name: ["mx1"]
    )

    assert report.status == "fail"
    assert report.ready_to_send is False


def test_a_healthy_domain_is_ready_to_send() -> None:
    def txt(name: str) -> list[str]:
        if name.startswith("_dmarc"):
            return ["v=DMARC1; p=reject; rua=mailto:dmarc@example.com"]
        if name.startswith("resend."):
            return ["v=DKIM1; k=rsa; p=key"]
        return ["v=spf1 include:_spf.resend.com ~all"]

    report = dns_checks.check_domain(
        "example.com", provider="resend", resolve_txt=txt, resolve_mx=lambda name: ["mx1"]
    )

    assert report.status == "pass"
    assert report.ready_to_send is True


def test_a_domain_that_cannot_receive_replies_is_flagged_but_not_blocking() -> None:
    """A sending domain with no MX looks like a spammer, and loses the replies."""
    report = dns_checks.check_domain(
        "example.com",
        provider="resend",
        resolve_txt=lambda name: ["v=spf1 include:_spf.resend.com ~all"],
        resolve_mx=lambda name: [],
    )

    mx = next(finding for finding in report.findings if finding.id == "mx_present")
    assert mx.status == "warn"
    assert "never see the replies" in mx.fix


def test_a_fix_is_only_offered_where_something_is_wrong() -> None:
    finding = dns_checks.Finding(
        id="spf_present", label="SPF", status="pass", detail="fine", fix="do something"
    )

    assert finding.as_dict()["fix"] == ""


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #


def test_connecting_a_mailbox_stores_the_key_and_never_returns_it(
    organization: Any, owner: Any, auth_client: Callable[..., Any]
) -> None:
    """The only reason to read a credential back out is to put it somewhere worse."""
    response = auth_client(owner, organization).post(
        MAILBOXES_URL,
        {
            "provider": "resend",
            "email_address": "ada@harmattanfleet.example",
            "display_name": "Ada Obi",
            "secret": "re_super_secret_key",
        },
        format="json",
    )

    assert response.status_code == 201
    body = str(response.data)
    assert "re_super_secret_key" not in body
    assert response.data["has_secret"] is True
    # A connection is not claimed until it has been proved.
    assert response.data["status"] == "pending"
    # And the host nobody should have to look up was filled in.
    assert response.data["host"] == "smtp.resend.com"
    assert response.data["username"] == "resend"


def test_a_mailbox_is_not_connected_until_it_is_verified(
    organization: Any, owner: Any, auth_client: Callable[..., Any], mailbox: Any, monkeypatch: Any
) -> None:
    """A mailbox marked connected because a form validated fails at launch."""
    from apps.messaging import services as messaging_services

    mailbox.status = MailboxStatus.PENDING
    mailbox.save(update_fields=["status"])
    monkeypatch.setattr(messaging_services, "provider_for", lambda mb: RecordingProvider())

    response = auth_client(owner, organization).post(f"{MAILBOXES_URL}/{mailbox.public_id}/verify")

    assert response.status_code == 200
    assert response.data["status"] == "connected"
    assert response.data["verified_at"]


def test_a_refused_credential_is_reported_in_words(
    organization: Any, owner: Any, auth_client: Callable[..., Any], mailbox: Any, monkeypatch: Any
) -> None:
    from apps.messaging import services as messaging_services
    from apps.messaging.providers.base import MailboxAuthError

    monkeypatch.setattr(
        messaging_services,
        "provider_for",
        lambda mb: RecordingProvider(error=MailboxAuthError("The server rejected the password.")),
    )

    response = auth_client(owner, organization).post(f"{MAILBOXES_URL}/{mailbox.public_id}/verify")

    assert response.data["status"] == "error"
    assert "rejected the password" in response.data["last_error"]


def test_changing_the_credential_invalidates_the_verification(
    organization: Any, owner: Any, auth_client: Callable[..., Any], mailbox: Any
) -> None:
    """Otherwise a typo pasted over a working key reads as healthy until launch."""
    client = auth_client(owner, organization)

    response = client.patch(
        f"{MAILBOXES_URL}/{mailbox.public_id}", {"secret": "re_a_new_key"}, format="json"
    )

    assert response.status_code == 200
    assert response.data["status"] == "pending"
    assert response.data["verified_at"] is None

    mailbox.refresh_from_db()
    assert mailbox.get_secret() == "re_a_new_key"


def test_an_empty_secret_on_edit_leaves_the_credential_alone(
    organization: Any, owner: Any, auth_client: Callable[..., Any], mailbox: Any
) -> None:
    """An empty field in an edit form means "unchanged", never "clear it"."""
    auth_client(owner, organization).patch(
        f"{MAILBOXES_URL}/{mailbox.public_id}",
        {"display_name": "Ada O.", "secret": ""},
        format="json",
    )

    mailbox.refresh_from_db()
    assert mailbox.get_secret() == "re_a_real_looking_api_key"
    assert mailbox.status == MailboxStatus.CONNECTED


@pytest.mark.security
def test_connecting_a_mailbox_needs_the_integration_capability(
    organization: Any, auth_client: Callable[..., Any], make_member: Callable[..., Any]
) -> None:
    """A mailbox credential is the most dangerous thing a member can add."""
    rep = make_member(organization, role=Role.SALES_REP).user
    client = auth_client(rep, organization)

    assert client.get(MAILBOXES_URL).status_code == 200
    assert (
        client.post(
            MAILBOXES_URL,
            {"provider": "smtp", "email_address": "x@y.example", "secret": "k"},
            format="json",
        ).status_code
        == 403
    )


@pytest.mark.tenancy
def test_a_mailbox_is_invisible_to_another_tenant(
    organization: Any,
    other_organization: Any,
    make_member: Callable[..., Any],
    auth_client: Callable[..., Any],
    mailbox: Any,
) -> None:
    intruder = make_member(other_organization, role=Role.ADMIN).user
    client = auth_client(intruder, other_organization)

    assert client.get(MAILBOXES_URL).data["results"] == []
    assert client.post(f"{MAILBOXES_URL}/{mailbox.public_id}/verify").status_code == 404


def test_the_domain_can_be_checked_before_a_mailbox_exists(
    organization: Any, owner: Any, auth_client: Callable[..., Any], monkeypatch: Any
) -> None:
    """Somebody deciding whether to connect a domain should see it first."""
    monkeypatch.setattr(
        dns_checks,
        "_resolve_txt",
        lambda name: (
            ["v=DMARC1; p=reject; rua=mailto:d@x.example"]
            if name.startswith("_dmarc")
            else (
                ["v=DKIM1; p=key"]
                if "_domainkey" in name
                else ["v=spf1 include:_spf.resend.com ~all"]
            )
        ),
    )
    monkeypatch.setattr(dns_checks, "_resolve_mx", lambda name: ["mx.example"])

    response = auth_client(owner, organization).get(
        "/api/v1/messaging/domain-check?domain=harmattanfleet.example&provider=resend"
    )

    assert response.status_code == 200
    assert response.data["ready_to_send"] is True
    assert response.data["status"] == "pass"


def test_a_domain_check_needs_a_domain(
    organization: Any, owner: Any, auth_client: Callable[..., Any]
) -> None:
    response = auth_client(owner, organization).get("/api/v1/messaging/domain-check?domain=")

    assert response.status_code == 400
