"""The last screen before anything is sent (PRD sections 36 and 8.4).

Section 36 lists five things to show before launch. Four of them are
arithmetic and are tested as such. The fifth -- compliance warnings -- is the
reason this file is long, because a warning is only worth having if it blocks
the thing it warns about.

**What these tests mostly defend is the difference between a warning and a
block.** A warning says "this will go worse than you expect". A block says
"we will not do this". The distinction is not severity but whose problem it
is: a mailbox still warming up is the customer's business, while emailing
Canadians without consent is a legal violation committed on their behalf.

So the central test is that `launch()` **refuses** when the panel blocks, and
that there is no flag to skip it. A panel that says "you may not send to
these 41 people" beside a working launch button is a panel nobody reads
twice.

The second theme is honesty about what we do not know. `policy_for` fails
closed, which is right -- but the first version of this panel then told the
customer that recipients "in Unconfigured market need prior consent", which
asserts a fact about the law when the truth is that no policy is on file.
Different problem, different fix, and a test for each.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import time
from typing import Any

import pytest

from apps.campaigns import prelaunch, services
from apps.campaigns.models import ApprovalMode, Campaign, PersonalizeMode
from apps.common.tenancy import tenant_context
from apps.companies import services as company_services
from apps.compliance.models import ConsentBasis, ConsentRecord, address_hash
from apps.compliance.policy_seed import seed_policies
from apps.contacts import services as contact_services
from apps.messaging.models import MailboxConnection, MailboxProvider, MailboxStatus
from apps.organizations.roles import Role

pytestmark = pytest.mark.django_db

CAMPAIGNS_URL = "/api/v1/campaigns"


@pytest.fixture
def policies() -> None:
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
            send_window_start=time(0, 0),
            send_window_end=time(23, 59),
            send_days=[0, 1, 2, 3, 4, 5, 6],
            domain_report={"ready_to_send": True},
        )
        connection.set_secret("re_key")
        connection.save()
        return connection


@pytest.fixture
def make_person(organization: Any) -> Callable[..., Any]:
    def _make(email: str, *, country: str = "NG") -> Any:
        with tenant_context(organization=organization):
            company, _ = company_services.upsert_company(
                organization=organization,
                source="test",
                domain=email.split("@", 1)[1],
                name="Prospect Ltd",
                country=country,
            )
            person, _ = contact_services.upsert_person(
                organization=organization,
                company=company,
                email=email,
                source="test",
                first_name="Kwame",
                full_name="Kwame Mensah",
                country=country,
            )
            return person

    return _make


@pytest.fixture
def campaign(organization: Any, mailbox: Any) -> Campaign:
    with tenant_context(organization=organization):
        created = Campaign.objects.create(
            organization=organization,
            name="Pre-launch campaign",
            approval_mode=ApprovalMode.AUTOMATIC,
            personalize_mode=PersonalizeMode.NONE,
        )
        created.mailboxes.add(mailbox)
        services.add_step(campaign=created, subject="Hello", body="A message.")
        return created


def codes(panel: Any) -> set[str]:
    return {note.code for note in panel.notes}


def blocking_codes(panel: Any) -> set[str]:
    return {note.code for note in panel.blocking}


# --------------------------------------------------------------------------- #
# The five things section 36 asks for
# --------------------------------------------------------------------------- #


def test_the_panel_reports_the_audience_and_the_volume(
    organization: Any, policies: Any, campaign: Any, make_person: Any
) -> None:
    with tenant_context(organization=organization):
        services.add_step(campaign=campaign, subject="Follow up", body="Again.", delay_days=3)
        services.enroll(
            campaign=campaign,
            people=[make_person(f"p{i}@prospect.example") for i in range(4)],
        )
        panel = prelaunch.build(campaign=campaign, with_samples=False)

    assert panel.audience == 4
    assert panel.active == 4
    assert panel.steps == 2
    # The upper bound, because stop_on_reply means the real number is lower.
    assert panel.max_messages == 8
    assert panel.daily_capacity > 0


def test_the_panel_writes_sample_messages(
    organization: Any, policies: Any, campaign: Any, make_person: Any
) -> None:
    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("one@prospect.example")])
        panel = prelaunch.build(campaign=campaign)

    assert panel.samples
    assert panel.samples[0]["to"] == "one@prospect.example"


def test_samples_can_be_skipped_because_they_cost_money(
    organization: Any, policies: Any, campaign: Any, make_person: Any
) -> None:
    """A client polling this for the audience count should not spend three
    model calls every time it refreshes."""
    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("one@prospect.example")])
        panel = prelaunch.build(campaign=campaign, with_samples=False)

    assert panel.samples == []


# --------------------------------------------------------------------------- #
# Blocking: the launch must actually be refused
# --------------------------------------------------------------------------- #


def test_the_panel_is_not_advisory(
    organization: Any, policies: Any, campaign: Any, make_person: Any
) -> None:
    """The central test of this file.

    The same checks that render the page gate the action, and there is no
    flag to skip them -- the way past a blocking note is to change the facts
    it describes.
    """
    with tenant_context(organization=organization):
        services.enroll(
            campaign=campaign, people=[make_person("ca@prospect.example", country="CA")]
        )
        panel = prelaunch.build(campaign=campaign, with_samples=False)

        assert not panel.can_launch
        with pytest.raises(services.CampaignError) as exc:
            services.launch(campaign=campaign)

    # The error carries the same words the panel showed.
    assert "consent" in str(exc.value).lower()


def test_consent_is_required_where_the_law_requires_it(
    organization: Any, policies: Any, campaign: Any, make_person: Any
) -> None:
    """Canada, under CASL. Counted per country because the fix differs per
    country and "41 recipients need consent" is actionable where "consent may
    be required" is not."""
    with tenant_context(organization=organization):
        services.enroll(
            campaign=campaign,
            people=[make_person(f"ca{i}@prospect.example", country="CA") for i in range(3)],
        )
        panel = prelaunch.build(campaign=campaign, with_samples=False)

    note = next(n for n in panel.notes if n.code == "consent_required")
    assert note.blocking
    assert note.count == 3
    assert "Canada" in note.message
    assert note.fix


def test_recorded_consent_clears_the_block(
    organization: Any, policies: Any, campaign: Any, make_person: Any
) -> None:
    with tenant_context(organization=organization):
        person = make_person("ca@prospect.example", country="CA")
        services.enroll(campaign=campaign, people=[person])
        ConsentRecord.objects.create(
            organization=organization,
            person=person,
            value=person.email,
            value_hash=address_hash(person.email),
            basis=ConsentBasis.CONSENT,
            source="signed form",
        )
        panel = prelaunch.build(campaign=campaign, with_samples=False)

    assert "consent_required" not in codes(panel)


def test_an_opt_out_country_needs_no_consent(
    organization: Any, policies: Any, campaign: Any, make_person: Any
) -> None:
    """Nigeria, Kenya, Ghana and the UK are opt-out regimes. If this ever
    fails, the seeded policies have drifted from section 62 and African
    outbound -- the product's primary market -- has silently stopped."""
    with tenant_context(organization=organization):
        services.enroll(
            campaign=campaign,
            people=[
                make_person("ng@prospect.example", country="NG"),
                make_person("ke@prospect.example", country="KE"),
                make_person("gh@prospect.example", country="GH"),
                make_person("gb@prospect.example", country="GB"),
            ],
        )
        panel = prelaunch.build(campaign=campaign, with_samples=False)

    assert "consent_required" not in codes(panel)
    assert panel.can_launch, [n.message for n in panel.blocking]


def test_an_eu_member_state_uses_the_eu_policy(
    organization: Any, policies: Any, campaign: Any, make_person: Any
) -> None:
    """Found against real data: a French prospect blocked a launch with "no
    policy is configured for FR" while an EU row sat right there.

    Membership is a fact, not a legal judgement, so mapping a member state
    onto the GDPR row is safe in a way that writing a national policy from
    memory would not be.
    """
    with tenant_context(organization=organization):
        services.enroll(
            campaign=campaign, people=[make_person("fr@prospect.example", country="FR")]
        )
        panel = prelaunch.build(campaign=campaign, with_samples=False)

    assert "policy_unconfigured" not in codes(panel)
    # The EU row requires consent, so this is still blocked -- but for the
    # right reason, naming the right law.
    note = next(n for n in panel.notes if n.code == "consent_required")
    assert "European Union" in note.message or "EU" in note.message


def test_an_unconfigured_market_says_so_rather_than_inventing_a_law(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    """``policy_for`` fails closed, which is right. Claiming the recipient's
    country requires consent is not: the truth is that no policy is on file.

    Deliberately runs without the ``policies`` fixture.
    """
    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("x@prospect.example")])
        panel = prelaunch.build(campaign=campaign, with_samples=False)

    assert "policy_unconfigured" in blocking_codes(panel)
    assert "consent_required" not in codes(panel)
    note = next(n for n in panel.notes if n.code == "policy_unconfigured")
    assert "no sending policy is configured" in note.message.lower()
    assert "Seed the regional policies" in note.fix


def test_an_unconfigured_market_is_not_blamed_on_a_postal_address(
    organization: Any, campaign: Any, make_person: Any
) -> None:
    """The fail-closed default sets ``postal_address_required`` too. Counting
    it would hand the customer the wrong thing to fix."""
    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("x@prospect.example")])
        panel = prelaunch.build(campaign=campaign, with_samples=False)

    assert "postal_address_missing" not in codes(panel)


def test_a_us_audience_needs_a_postal_address(
    organization: Any, policies: Any, campaign: Any, make_person: Any
) -> None:
    """CAN-SPAM requires one in the footer. Until 3.5 nothing supplied one at
    all, so every message omitted it."""
    with tenant_context(organization=organization):
        services.enroll(
            campaign=campaign, people=[make_person("us@prospect.example", country="US")]
        )
        panel = prelaunch.build(campaign=campaign, with_samples=False)

    note = next(n for n in panel.notes if n.code == "postal_address_missing")
    assert note.blocking
    assert "United States" in note.message
    assert "workspace settings" in note.fix


def test_a_postal_address_clears_the_block(
    organization: Any, policies: Any, campaign: Any, make_person: Any
) -> None:
    organization.postal_address = "12 Marina Road, Lagos, Nigeria"
    organization.save(update_fields=["postal_address"])

    with tenant_context(organization=organization):
        services.enroll(
            campaign=campaign, people=[make_person("us@prospect.example", country="US")]
        )
        panel = prelaunch.build(campaign=campaign, with_samples=False)

    assert "postal_address_missing" not in codes(panel)
    assert panel.can_launch, [n.message for n in panel.blocking]


def test_the_postal_address_reaches_the_footer(
    organization: Any, policies: Any, campaign: Any, make_person: Any
) -> None:
    """The point of the field. It was a parameter with no source."""
    from apps.messaging.delivery import footer_text

    organization.postal_address = "12 Marina Road, Lagos, Nigeria"
    organization.save(update_fields=["postal_address"])

    footer = footer_text(
        organization=organization,
        unsubscribe_url="https://example.test/u/abc",
        postal_address=organization.postal_address,
    )

    assert "12 Marina Road" in footer


def test_an_empty_campaign_cannot_launch(organization: Any, policies: Any, mailbox: Any) -> None:
    with tenant_context(organization=organization):
        bare = Campaign.objects.create(organization=organization, name="Bare")
        bare.mailboxes.add(mailbox)
        panel = prelaunch.build(campaign=bare, with_samples=False)

    assert not panel.can_launch
    assert "not_ready" in blocking_codes(panel)


# --------------------------------------------------------------------------- #
# Warnings: real problems the customer may have reasons about
# --------------------------------------------------------------------------- #


def test_an_unauthenticated_domain_warns_without_blocking(
    organization: Any, policies: Any, campaign: Any, mailbox: Any, make_person: Any
) -> None:
    """3.2 found exactly this on trynobot.com: valid SPF that does not name
    the sender, so SPF fails on every message. Severe, but a deliverability
    problem rather than a legal one, and DNS may be propagating."""
    mailbox.domain_report = {
        "ready_to_send": False,
        "findings": [
            {
                "blocking": True,
                "detail": "SPF does not include the sender.",
                "fix": "Add include:_spf.resend.com to the existing record.",
            }
        ],
    }
    mailbox.save(update_fields=["domain_report"])

    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("one@prospect.example")])
        panel = prelaunch.build(campaign=campaign, with_samples=False)

    note = next(n for n in panel.notes if n.code == "domain_not_ready")
    assert not note.blocking
    assert "include:_spf.resend.com" in note.fix
    assert panel.can_launch


def test_a_warming_mailbox_warns_with_the_number(
    organization: Any, policies: Any, campaign: Any, mailbox: Any, make_person: Any
) -> None:
    from django.utils import timezone

    mailbox.warmup_started_on = timezone.localdate()
    mailbox.save(update_fields=["warmup_started_on"])

    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("one@prospect.example")])
        panel = prelaunch.build(campaign=campaign, with_samples=False)

    note = next(n for n in panel.notes if n.code == "mailbox_warming_up")
    assert not note.blocking
    assert note.count == 20
    assert panel.can_launch


def test_an_audience_that_takes_too_long_is_named(
    organization: Any, policies: Any, campaign: Any, mailbox: Any, make_person: Any
) -> None:
    """Three weeks of sending is three weeks in which the reason to contact
    the last of them goes stale."""
    mailbox.daily_limit = 1
    mailbox.save(update_fields=["daily_limit"])

    with tenant_context(organization=organization):
        services.enroll(
            campaign=campaign,
            people=[make_person(f"s{i}@prospect.example") for i in range(30)],
        )
        panel = prelaunch.build(campaign=campaign, with_samples=False)

    note = next(n for n in panel.notes if n.code == "slow_pass")
    assert not note.blocking
    assert note.count == 30
    assert "stale" in note.message


def test_somebody_who_opted_out_after_enrolling_is_reported(
    organization: Any, policies: Any, campaign: Any, make_person: Any
) -> None:
    """Enrolment refuses a suppressed address, so this is the gap between
    then and now. The audience number on the page has to be honest."""
    from apps.compliance import services as compliance

    with tenant_context(organization=organization):
        person = make_person("later@prospect.example")
        services.enroll(campaign=campaign, people=[person])
        compliance.suppress(
            organization=organization,
            address=person.email,
            reason="unsubscribed",
            source="test",
        )
        panel = prelaunch.build(campaign=campaign, with_samples=False)

    note = next(n for n in panel.notes if n.code == "suppressed_in_audience")
    assert not note.blocking
    assert note.count == 1


# --------------------------------------------------------------------------- #
# The API
# --------------------------------------------------------------------------- #


def test_the_pre_launch_endpoint_returns_the_panel(
    organization: Any, policies: Any, owner: Any, campaign: Any, make_person: Any, auth_client: Any
) -> None:
    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("one@prospect.example")])

    client = auth_client(owner, organization)
    response = client.get(f"{CAMPAIGNS_URL}/{campaign.public_id}/pre-launch?samples=false")

    assert response.status_code == 200
    body = response.json()
    assert body["audience"] == 1
    assert body["can_launch"] is True
    assert body["samples"] == []
    assert "estimated_ai_cost_micro_usd" in body
    assert isinstance(body["notes"], list)


def test_launching_through_the_api_records_who_did_it(
    organization: Any, policies: Any, owner: Any, campaign: Any, make_person: Any, auth_client: Any
) -> None:
    """Section 8.4. A campaign that starts itself has nobody to answer for it."""
    from apps.audit.models import AuditAction, AuditLog

    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("one@prospect.example")])

    client = auth_client(owner, organization)
    response = client.post(f"{CAMPAIGNS_URL}/{campaign.public_id}/launch")

    assert response.status_code == 200
    assert response.json()["status"] == "running"
    campaign.refresh_from_db()
    assert campaign.launched_by_id == owner.pk

    with tenant_context(organization=organization):
        assert AuditLog.objects.filter(
            organization=organization, action=AuditAction.CAMPAIGN_LAUNCHED
        ).exists()


def test_the_api_refuses_a_launch_the_panel_blocks(
    organization: Any, policies: Any, owner: Any, campaign: Any, make_person: Any, auth_client: Any
) -> None:
    with tenant_context(organization=organization):
        services.enroll(
            campaign=campaign, people=[make_person("ca@prospect.example", country="CA")]
        )

    client = auth_client(owner, organization)
    response = client.post(f"{CAMPAIGNS_URL}/{campaign.public_id}/launch")

    assert response.status_code == 400
    assert "consent" in str(response.json()).lower()
    campaign.refresh_from_db()
    assert campaign.status == "draft"


def test_a_member_who_may_draft_cannot_launch(
    organization: Any,
    policies: Any,
    campaign: Any,
    make_person: Any,
    make_member: Any,
    auth_client: Any,
) -> None:
    """Section 66 gives launching its own capability for a reason: the person
    who may draft a campaign is not necessarily the person who may send four
    hundred emails under the company's name."""
    with tenant_context(organization=organization):
        services.enroll(campaign=campaign, people=[make_person("one@prospect.example")])

    # A sales rep may see campaigns and may not launch one.
    member = make_member(organization=organization, role=Role.SALES_REP)
    client = auth_client(member.user, organization)

    launched = client.post(f"{CAMPAIGNS_URL}/{campaign.public_id}/launch")
    read = client.get(f"{CAMPAIGNS_URL}/{campaign.public_id}")

    assert read.status_code == 200, "a member can still see the campaign"
    assert launched.status_code == 403
    campaign.refresh_from_db()
    assert campaign.status == "draft"


def test_the_status_cannot_be_patched(
    organization: Any, policies: Any, owner: Any, campaign: Any, auth_client: Any
) -> None:
    """Otherwise it is a way to start sending without planning a single
    message, recording who approved it, or passing the panel."""
    client = auth_client(owner, organization)

    response = client.patch(
        f"{CAMPAIGNS_URL}/{campaign.public_id}",
        {"status": "running"},
        format="json",
    )

    assert response.status_code == 200
    campaign.refresh_from_db()
    assert campaign.status == "draft"


def test_another_organization_cannot_see_the_campaign(
    organization: Any, policies: Any, campaign: Any, other_organization: Any, auth_client: Any
) -> None:
    client = auth_client(other_organization.created_by, other_organization)

    response = client.get(f"{CAMPAIGNS_URL}/{campaign.public_id}")

    assert response.status_code == 404
