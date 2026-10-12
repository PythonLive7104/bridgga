"""Abuse prevention (PRD section 64).

Section 64 lists seven detections and six actions. The actions are not
interchangeable, and the line between them is what most of this file defends.

**A machine may slow a customer down. It may not end their business.** Warn,
throttle and pause are reversible: a false positive costs a delay somebody
undoes in a click, and not acting on a 0.6% complaint rate costs a sending
domain -- somebody else's too, on a shared provider IP. Identity
verification, review and suspension are not reversible in the way that
matters, so they are recorded as recommended and a person decides.
``apply()`` raises rather than letting a caller forget that.

**A rate worth mentioning is not a rate worth stopping somebody over**, and
the difference is sample size. At fifty messages, 0.3% is one person, and
pausing a campaign because one recipient clicked a button would make the
feature resented and then switched off.

**No detector decides whether something "is spam."** Each one checks
something mechanical -- a shortener, a punycode host, a credential request, a
measured rate. A judgement dressed as a finding is exactly what section 8.9
forbids, and this is the module most tempted by it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import time as clock
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from apps.campaigns import scheduler, services
from apps.campaigns.models import (
    ApprovalMode,
    Campaign,
    CampaignStatus,
    Message,
    MessageStatus,
    PersonalizeMode,
)
from apps.common.tenancy import tenant_context
from apps.companies import services as company_services
from apps.compliance import abuse
from apps.compliance import abuse_detectors as detectors
from apps.compliance.abuse_models import (
    AbuseFinding,
    AbuseKind,
    Action,
    EnforcementAction,
    Severity,
)
from apps.contacts import services as contact_services
from apps.messaging.models import MailboxConnection, MailboxProvider, MailboxStatus

pytestmark = pytest.mark.django_db

FINDINGS_URL = "/api/v1/compliance/abuse-findings"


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
            domain_report={"ready_to_send": True},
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
                full_name="A Buyer",
                country="NG",
            )
            return person

    return _make


@pytest.fixture
def campaign(organization: Any, mailbox: Any, make_person: Any) -> Campaign:
    with tenant_context(organization=organization):
        created = Campaign.objects.create(
            organization=organization,
            name="Abuse test",
            approval_mode=ApprovalMode.AUTOMATIC,
            personalize_mode=PersonalizeMode.NONE,
        )
        created.mailboxes.add(mailbox)
        services.add_step(campaign=created, subject="Hello", body="A plain message.")
        services.enroll(campaign=created, people=[make_person("one@prospect.example")])
        return created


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


def set_reputation(mailbox: Any, *, sent: int, complaints: int = 0, bounces: int = 0) -> None:
    MailboxConnection.all_objects.filter(pk=mailbox.pk).update(
        sent_total=sent, complained_total=complaints, bounced_total=bounces
    )
    mailbox.refresh_from_db()


class _Provider:
    def verify(self, mailbox: Any) -> None:
        pass

    def send(self, **kwargs: Any) -> str:
        return "<x@example>"


# --------------------------------------------------------------------------- #
# The line between a machine and a person
# --------------------------------------------------------------------------- #


def test_a_machine_cannot_suspend_an_account(organization: Any) -> None:
    """The central guarantee, expressed as a precondition rather than a
    convention: a future caller cannot suspend somebody by forgetting to
    pass a name."""
    with tenant_context(organization=organization):
        finding = AbuseFinding.objects.create(
            organization=organization,
            kind=AbuseKind.PHISHING_CONTENT,
            severity=Severity.CRITICAL,
            detail="Asks for a password.",
            fingerprint="test-1",
        )

        with pytest.raises(ValueError) as exc:
            abuse.apply(
                organization=organization,
                finding_row=finding,
                action=Action.SUSPENDED,
                reason="bad",
            )

    assert "needs a person" in str(exc.value)


def test_a_machine_cannot_demand_identity_verification(organization: Any) -> None:
    with tenant_context(organization=organization):
        finding = AbuseFinding.objects.create(
            organization=organization,
            kind=AbuseKind.SUSPICIOUS_SIGNUP,
            severity=Severity.NOTICE,
            detail="Disposable domain.",
            fingerprint="test-2",
        )

        with pytest.raises(ValueError):
            abuse.apply(
                organization=organization,
                finding_row=finding,
                action=Action.VERIFICATION_REQUESTED,
                reason="check",
            )


def test_a_person_can_suspend(organization: Any, owner: Any) -> None:
    with tenant_context(organization=organization):
        finding = AbuseFinding.objects.create(
            organization=organization,
            kind=AbuseKind.PHISHING_CONTENT,
            severity=Severity.CRITICAL,
            detail="Asks for a password.",
            fingerprint="test-3",
        )
        action = abuse.apply(
            organization=organization,
            finding_row=finding,
            action=Action.SUSPENDED,
            reason="Reviewed and confirmed.",
            user=owner,
        )

    assert action.applied_by_id == owner.pk
    assert action.was_automatic is False


def test_an_automatic_action_records_that_nobody_took_it(organization: Any, mailbox: Any) -> None:
    """A customer asking "who stopped my campaign?" gets either a name or
    "we did, automatically, and here is the measurement"."""
    set_reputation(mailbox, sent=500, complaints=4)

    with tenant_context(organization=organization):
        abuse.sweep(organization=organization)
        action = EnforcementAction.objects.filter(action=Action.SENDING_PAUSED).first()

    assert action is not None
    assert action.was_automatic is True
    assert action.applied_by is None
    assert "0.80%" in action.reason or "complaint" in action.reason.lower()


# --------------------------------------------------------------------------- #
# Two thresholds, because sample size matters
# --------------------------------------------------------------------------- #


def test_one_complaint_in_fifty_does_not_pause_anybody(organization: Any, mailbox: Any) -> None:
    """2% looks terrible and is one person. Pausing on it would make the
    feature resented and then switched off."""
    set_reputation(mailbox, sent=50, complaints=1)

    with tenant_context(organization=organization):
        findings = detectors.check_mailbox_rates(mailbox)

    assert findings, "it is still worth mentioning"
    assert all(finding.severity == Severity.NOTICE for finding in findings)


def test_a_complaint_rate_over_half_a_percent_at_scale_pauses(
    organization: Any, mailbox: Any
) -> None:
    """Gmail's "never reach" number, with a sample big enough that it is not
    one person."""
    set_reputation(mailbox, sent=400, complaints=3)

    with tenant_context(organization=organization):
        findings = detectors.check_mailbox_rates(mailbox)

    assert any(finding.severity == Severity.SERIOUS for finding in findings)


def test_five_complaints_in_a_day_pauses_whatever_the_rate_says(
    organization: Any, mailbox: Any
) -> None:
    """A percentage can hide five angry people behind a large denominator."""
    from apps.messaging.event_models import EventType, MessageEvent

    set_reputation(mailbox, sent=100_000, complaints=5)
    with tenant_context(organization=organization):
        for index in range(5):
            MessageEvent.objects.create(
                organization=organization,
                mailbox=mailbox,
                event_type=EventType.COMPLAINED,
                provider="resend",
                provider_event_id=f"evt-{index}",
                recipient=f"p{index}@prospect.example",
                occurred_at=timezone.now(),
            )

        findings = detectors.check_mailbox_rates(mailbox)

    # The rate is 0.005%, far under every threshold.
    assert mailbox.complaint_rate < detectors.COMPLAIN_WARN_RATE
    assert any(
        finding.severity == Severity.SERIOUS and "last 24 hours" in finding.detail
        for finding in findings
    )


def test_a_tenth_of_a_list_bouncing_pauses(organization: Any, mailbox: Any) -> None:
    set_reputation(mailbox, sent=300, bounces=35)

    with tenant_context(organization=organization):
        findings = detectors.check_mailbox_rates(mailbox)

    bounce = next(f for f in findings if f.kind == AbuseKind.BOUNCE_RATE)
    assert bounce.severity == Severity.SERIOUS
    assert "stale or bought" in bounce.fix


def test_a_clean_mailbox_produces_nothing(organization: Any, mailbox: Any) -> None:
    set_reputation(mailbox, sent=1000, complaints=1, bounces=10)

    with tenant_context(organization=organization):
        assert detectors.check_mailbox_rates(mailbox) == []


# --------------------------------------------------------------------------- #
# Pausing happens at the level the problem is at
# --------------------------------------------------------------------------- #


def test_one_bad_mailbox_does_not_stop_the_others(organization: Any, mailbox: Any) -> None:
    """A complaint rate belongs to one sender. Stopping the rest is a false
    positive of its own."""
    with tenant_context(organization=organization):
        healthy = MailboxConnection(
            organization=organization,
            provider=MailboxProvider.RESEND,
            email_address="chidi@harmattanfleet.example",
            status=MailboxStatus.CONNECTED,
        )
        healthy.set_secret("another")
        healthy.save()

    set_reputation(mailbox, sent=400, complaints=3)

    with tenant_context(organization=organization):
        abuse.sweep(organization=organization)

    mailbox.refresh_from_db()
    healthy.refresh_from_db()
    assert mailbox.status == MailboxStatus.PAUSED
    assert healthy.status == MailboxStatus.CONNECTED


def test_a_paused_organization_sends_nothing_and_says_why(
    organization: Any, mailbox: Any, campaign: Any
) -> None:
    """A campaign that silently sends nothing is a support ticket."""
    when = workday()
    with tenant_context(organization=organization):
        services.launch(campaign=campaign, now=when)
        set_reputation(mailbox, sent=400, complaints=3)
        abuse.sweep(organization=organization)

        report = scheduler.run_due(now=when, provider=_Provider())

    assert report.sent == 0
    assert report.held >= 1
    assert any("spam" in reason.lower() for reason in report.reasons), report.reasons


def test_an_opt_out_pattern_throttles_rather_than_stops(
    organization: Any, mailbox: Any, campaign: Any, make_person: Any
) -> None:
    """The guard blocks each one, so nobody is harmed directly. What it means
    is a list being rebuilt without reconciling the suppression list -- worth
    slowing down, not worth stopping."""
    when = workday()
    with tenant_context(organization=organization):
        services.launch(campaign=campaign, now=when)
        step = campaign.steps.first()
        # Fabricate the blocked history the guard would have produced. One
        # enrolment each, because 3.3's unique(enrolment, step) is exactly
        # what stops a person being messaged twice for one step.
        people = [make_person(f"blocked{index}@prospect.example") for index in range(12)]
        for enrollment in services.enroll(campaign=campaign, people=people).enrolled:
            Message.all_objects.filter(enrollment=enrollment).delete()
            Message.objects.create(
                organization=organization,
                campaign=campaign,
                enrollment=enrollment,
                step=step,
                person=enrollment.person,
                mailbox=mailbox,
                scheduled_for=when,
                to_address=enrollment.person.email,
                status=MessageStatus.BLOCKED,
                blocked_reason="unsubscribed",
            )

        findings = detectors.check_opt_out_violations(organization)

    assert len(findings) == 1
    assert findings[0].kind == AbuseKind.OPT_OUT_VIOLATION
    assert abuse.AUTOMATIC_RESPONSE[AbuseKind.OPT_OUT_VIOLATION] == Action.THROTTLED


def test_throttling_halves_the_limit_rather_than_zeroing_it(
    organization: Any, mailbox: Any
) -> None:
    before = mailbox.daily_limit
    with tenant_context(organization=organization):
        finding = AbuseFinding.objects.create(
            organization=organization,
            kind=AbuseKind.OPT_OUT_VIOLATION,
            severity=Severity.SERIOUS,
            detail="Stale list.",
            fingerprint="throttle-1",
        )
        abuse.apply(
            organization=organization,
            finding_row=finding,
            action=Action.THROTTLED,
            reason="Stale list.",
        )

    mailbox.refresh_from_db()
    assert mailbox.daily_limit == before // 2
    assert mailbox.status == MailboxStatus.CONNECTED, "slowed, not stopped"


# --------------------------------------------------------------------------- #
# Content, checked before launch
# --------------------------------------------------------------------------- #


def test_a_shortened_link_is_a_warning_not_a_block() -> None:
    """It hides the destination and hurts deliverability, but plenty of
    honest senders use one."""
    findings = detectors.check_links("Have a look: https://bit.ly/3xYzAbc")

    assert len(findings) == 1
    assert findings[0].kind == AbuseKind.MALICIOUS_LINK
    assert findings[0].severity == Severity.SERIOUS


@pytest.mark.parametrize(
    "text",
    [
        "Open http://192.168.14.22/login to continue",
        "Visit https://xn--pystack-9za.com/pay",
        "Go to http://paystack.com@evil.example/login",
    ],
)
def test_a_forged_destination_is_critical(text: str) -> None:
    """Each of these hides where the recipient actually goes. The last is the
    @ trick: everything before it is ignored."""
    findings = detectors.check_links(text)

    assert findings
    assert findings[0].severity == Severity.CRITICAL


def test_an_ordinary_link_is_fine() -> None:
    findings = detectors.check_links(
        "Our write-up is at https://trynobot.com/blog/after-hours-chat"
    )

    assert findings == []


@pytest.mark.parametrize(
    "text",
    [
        "Please verify your password to continue.",
        "Your account will be suspended unless you confirm your account details.",
        "Enter your OTP code to proceed.",
    ],
)
def test_asking_for_credentials_is_critical(text: str) -> None:
    """No cold email has a reason to. This is what a phishing filter looks
    for, and a customer sending it would burn the domain."""
    findings = detectors.check_content(text)

    assert findings
    assert findings[0].kind == AbuseKind.PHISHING_CONTENT
    assert findings[0].severity == Severity.CRITICAL


def test_claiming_to_be_a_bank_is_critical() -> None:
    findings = detectors.check_content("We are writing on behalf of your bank.")

    assert any(finding.severity == Severity.CRITICAL for finding in findings)


def test_urgency_alone_is_not_a_finding() -> None:
    """Plenty of honest emails have a deadline. It counts only with a link or
    a credential ask, which is the shape of a real attempt."""
    alone = detectors.check_content("Our pilot slots close within 24 hours.")
    with_link = detectors.check_content(
        "Final notice: confirm within 24 hours at https://example.test/x"
    )

    assert alone == []
    assert with_link


def test_ordinary_sales_copy_produces_nothing() -> None:
    """The detector most tempted to be a spam classifier. If this ever
    fails, it has become one."""
    findings = detectors.check_content(
        "Noticed you are hiring two paid media buyers. We build campaign "
        "reporting that keeps per-account margin visible. Worth a look? "
        "Happy to send a one-page sample. Reply to stop hearing from me."
    )

    assert findings == []


def test_a_campaign_with_a_phishing_phrase_cannot_launch(organization: Any, campaign: Any) -> None:
    """Checked before launch, because a link cannot become malicious after it
    is sent and a campaign stopped mid-flight has already delivered."""
    from apps.campaigns import prelaunch

    with tenant_context(organization=organization):
        step = campaign.steps.first()
        step.body = "Please verify your password at https://example.test/login"
        step.save(update_fields=["body"])

        panel = prelaunch.build(campaign=campaign, with_samples=False)

        assert not panel.can_launch
        with pytest.raises(services.CampaignError):
            services.launch(campaign=campaign)

    assert AbuseKind.PHISHING_CONTENT in {note.code for note in panel.blocking}


def test_a_campaign_with_a_shortener_can_still_launch(organization: Any, campaign: Any) -> None:
    """A warning, not a block. The customer may have a reason."""
    from apps.campaigns import prelaunch

    with tenant_context(organization=organization):
        step = campaign.steps.first()
        step.body = "Details here: https://bit.ly/3abcdef"
        step.save(update_fields=["body"])

        panel = prelaunch.build(campaign=campaign, with_samples=False)

    assert panel.can_launch
    assert AbuseKind.MALICIOUS_LINK in {note.code for note in panel.notes}


def test_a_variants_copy_is_checked_too(organization: Any, campaign: Any) -> None:
    """Otherwise an arm nobody read goes out unchecked."""
    from apps.campaigns import prelaunch

    with tenant_context(organization=organization):
        step = campaign.steps.first()
        services.add_variant(
            step=step,
            label="B",
            subject="Quick one",
            body="Confirm your account details at https://example.test/x",
        )

        panel = prelaunch.build(campaign=campaign, with_samples=False)

    assert not panel.can_launch


# --------------------------------------------------------------------------- #
# Signups
# --------------------------------------------------------------------------- #


def test_a_disposable_domain_is_a_notice_never_a_block(organization: Any, make_user: Any) -> None:
    """Real people use forwarding services. The most this justifies is a
    human glance."""
    organization.created_by = make_user(email="someone@mailinator.com")
    organization.save(update_fields=["created_by"])

    with tenant_context(organization=organization):
        findings = detectors.check_signup(organization)

    assert len(findings) == 1
    assert findings[0].severity == Severity.NOTICE
    assert findings[0].kind == AbuseKind.SUSPICIOUS_SIGNUP


def test_an_ordinary_signup_produces_nothing(organization: Any) -> None:
    with tenant_context(organization=organization):
        assert detectors.check_signup(organization) == []


def test_a_signup_notice_only_ever_asks_for_a_review(organization: Any) -> None:
    """Never a suspension, and never automatically."""
    assert abuse.HUMAN_RESPONSE[AbuseKind.SUSPICIOUS_SIGNUP] == Action.REVIEW_REQUESTED
    assert AbuseKind.SUSPICIOUS_SIGNUP not in abuse.AUTOMATIC_RESPONSE


# --------------------------------------------------------------------------- #
# Findings do not flood, and they close
# --------------------------------------------------------------------------- #


def test_the_same_condition_twice_is_one_finding(organization: Any, mailbox: Any) -> None:
    """A detector running every five minutes must not drown the real signal
    in its own repetitions."""
    set_reputation(mailbox, sent=400, complaints=3)

    with tenant_context(organization=organization):
        abuse.sweep(organization=organization)
        abuse.sweep(organization=organization)

        findings = AbuseFinding.objects.filter(kind=AbuseKind.COMPLAINT_RATE)

    assert findings.count() == 1
    assert findings.first().times_seen == 2


def test_a_moving_rate_is_still_the_same_finding(organization: Any, mailbox: Any) -> None:
    """The fingerprint excludes the numbers, or every tick would open a new
    finding."""
    set_reputation(mailbox, sent=400, complaints=3)
    with tenant_context(organization=organization):
        abuse.sweep(organization=organization)

    set_reputation(mailbox, sent=400, complaints=4)
    with tenant_context(organization=organization):
        abuse.sweep(organization=organization)
        findings = AbuseFinding.objects.filter(kind=AbuseKind.COMPLAINT_RATE)

    assert findings.count() == 1
    # The detail is refreshed, because the numbers moved.
    assert "1.00%" in findings.first().detail


def test_a_cleared_condition_closes_its_finding(organization: Any, mailbox: Any) -> None:
    """Otherwise the panel shows a problem the customer already fixed, which
    teaches people to ignore the panel."""
    set_reputation(mailbox, sent=400, complaints=3)
    with tenant_context(organization=organization):
        abuse.sweep(organization=organization)
        assert abuse.open_findings(organization).count() >= 1

        set_reputation(mailbox, sent=4000, complaints=3)
        abuse.sweep(organization=organization)

        complaint = AbuseFinding.objects.get(kind=AbuseKind.COMPLAINT_RATE)

    assert complaint.resolved_at is not None
    assert "no longer holds" in complaint.resolution


def test_clearing_a_condition_does_not_unpause_sending(organization: Any, mailbox: Any) -> None:
    """The thing that cleared the rate might have been the pause. Undoing it
    is a person's decision."""
    set_reputation(mailbox, sent=400, complaints=3)
    with tenant_context(organization=organization):
        abuse.sweep(organization=organization)
        set_reputation(mailbox, sent=4000, complaints=3)
        abuse.sweep(organization=organization)

        paused, why = abuse.is_sending_paused(organization)

    assert paused is True
    assert why


def test_a_content_finding_is_not_auto_resolved(organization: Any, mailbox: Any) -> None:
    """A shortened link does not stop being a shortened link because a sweep
    ran. Only a person or an edit clears it."""
    with tenant_context(organization=organization):
        finding = AbuseFinding.objects.create(
            organization=organization,
            kind=AbuseKind.MALICIOUS_LINK,
            severity=Severity.SERIOUS,
            detail="Uses a shortener.",
            fingerprint="content-1",
        )
        abuse.sweep(organization=organization)
        finding.refresh_from_db()

    assert finding.resolved_at is None


# --------------------------------------------------------------------------- #
# Undoing, which is what makes automating acceptable
# --------------------------------------------------------------------------- #


def test_a_person_can_undo_an_automatic_pause(organization: Any, owner: Any, mailbox: Any) -> None:
    set_reputation(mailbox, sent=400, complaints=3)

    with tenant_context(organization=organization):
        abuse.sweep(organization=organization)
        action = EnforcementAction.objects.get(action=Action.SENDING_PAUSED)

        abuse.revert(action_row=action, user=owner)

        paused, _ = abuse.is_sending_paused(organization)

    action.refresh_from_db()
    mailbox.refresh_from_db()
    assert paused is False
    assert action.reverted_by_id == owner.pk
    # Back to PENDING, not CONNECTED: 3.2's rule is that a mailbox is
    # connected only when something proved it.
    assert mailbox.status == MailboxStatus.PENDING


def test_reverting_twice_is_harmless(organization: Any, owner: Any, mailbox: Any) -> None:
    set_reputation(mailbox, sent=400, complaints=3)

    with tenant_context(organization=organization):
        abuse.sweep(organization=organization)
        action = EnforcementAction.objects.get(action=Action.SENDING_PAUSED)
        abuse.revert(action_row=action, user=owner)
        first = action.reverted_at
        abuse.revert(action_row=action, user=owner)
        action.refresh_from_db()

    assert action.reverted_at == first


def test_a_paused_campaign_is_not_resumed_by_the_sweep(
    organization: Any, mailbox: Any, campaign: Any
) -> None:
    when = workday()
    with tenant_context(organization=organization):
        services.launch(campaign=campaign, now=when)
        finding = AbuseFinding.objects.create(
            organization=organization,
            kind=AbuseKind.MALICIOUS_LINK,
            severity=Severity.CRITICAL,
            detail="Forged host.",
            fingerprint="camp-1",
            campaign=campaign,
        )
        abuse.apply(
            organization=organization,
            finding_row=finding,
            action=Action.CAMPAIGN_PAUSED,
            reason="Forged host.",
        )
        campaign.refresh_from_db()
        assert campaign.status == CampaignStatus.PAUSED

        abuse.sweep(organization=organization)
        campaign.refresh_from_db()

    assert campaign.status == CampaignStatus.PAUSED


# --------------------------------------------------------------------------- #
# The API
# --------------------------------------------------------------------------- #


def test_a_finding_carries_the_numbers_it_rests_on(
    organization: Any, owner: Any, mailbox: Any, auth_client: Any
) -> None:
    """Section 8.9: "your complaint rate is too high" without the numbers is
    an accusation."""
    set_reputation(mailbox, sent=400, complaints=3)
    with tenant_context(organization=organization):
        abuse.sweep(organization=organization)

    client = auth_client(owner, organization)
    body = client.get(f"{FINDINGS_URL}?open=true").json()

    row = next(r for r in body["results"] if r["kind"] == AbuseKind.COMPLAINT_RATE)
    assert row["evidence"]["complaints"] == 3
    assert row["evidence"]["sent"] == 400
    assert row["fix"]
    assert row["actions"][0]["automatic"] is True


def test_a_customer_can_dismiss_a_finding_they_think_is_wrong(
    organization: Any, owner: Any, mailbox: Any, auth_client: Any
) -> None:
    """Kept rather than deleted: a detector that keeps being dismissed on the
    same condition is a detector that is wrong, and that is only visible if
    the dismissals are still there."""
    set_reputation(mailbox, sent=400, complaints=3)
    with tenant_context(organization=organization):
        abuse.sweep(organization=organization)
        finding = AbuseFinding.objects.get(kind=AbuseKind.COMPLAINT_RATE)

    client = auth_client(owner, organization)
    response = client.post(
        f"{FINDINGS_URL}/{finding.public_id}/dismiss",
        {"reason": "A competitor reported us."},
        format="json",
    )

    assert response.status_code == 200
    finding.refresh_from_db()
    assert finding.resolved_at is not None
    assert finding.dismissed_by_id == owner.pk


def test_a_customer_can_undo_a_pause_through_the_api(
    organization: Any, owner: Any, mailbox: Any, auth_client: Any
) -> None:
    set_reputation(mailbox, sent=400, complaints=3)
    with tenant_context(organization=organization):
        abuse.sweep(organization=organization)
        finding = AbuseFinding.objects.get(kind=AbuseKind.COMPLAINT_RATE)
        action = finding.actions.get(action=Action.SENDING_PAUSED)

    client = auth_client(owner, organization)
    response = client.post(
        f"{FINDINGS_URL}/{finding.public_id}/revert?action_id={action.public_id}"
    )

    assert response.status_code == 200
    action.refresh_from_db()
    assert action.reverted_at is not None


def test_a_sales_rep_cannot_undo_an_enforcement(
    organization: Any, mailbox: Any, make_member: Any, auth_client: Any
) -> None:
    from apps.organizations.roles import Role

    set_reputation(mailbox, sent=400, complaints=3)
    with tenant_context(organization=organization):
        abuse.sweep(organization=organization)
        finding = AbuseFinding.objects.get(kind=AbuseKind.COMPLAINT_RATE)
        action = finding.actions.get(action=Action.SENDING_PAUSED)

    member = make_member(organization=organization, role=Role.SALES_REP)
    client = auth_client(member.user, organization)

    readable = client.get(f"{FINDINGS_URL}/{finding.public_id}")
    reverted = client.post(
        f"{FINDINGS_URL}/{finding.public_id}/revert?action_id={action.public_id}"
    )

    assert readable.status_code == 200, "a rep can see why sending stopped"
    assert reverted.status_code == 403


def test_findings_are_scoped_to_one_organization(
    organization: Any, other_organization: Any, mailbox: Any, auth_client: Any
) -> None:
    set_reputation(mailbox, sent=400, complaints=3)
    with tenant_context(organization=organization):
        abuse.sweep(organization=organization)

    client = auth_client(other_organization.created_by, other_organization)
    body = client.get(FINDINGS_URL).json()

    assert body["count"] == 0
