"""Deals, customers and revenue attribution (PRD sections 46 and 80).

Four things are defended here, and three of them are about numbers the
product refuses to produce.

**An estimate is not an agreement.** An opportunity's value is what somebody
hoped to sell. A deal's amount is what was signed. Winning a card does not
create a deal, and recording one requires a figure rather than defaulting to
the estimate — otherwise the revenue report becomes a report of hopes.

**An agreement is not money received.** A signed annual contract is a
commitment that produces revenue over a year, some of which may never arrive.
Booked and recognised are separate fields and are never added.

**Unattributed revenue is named, not hidden and not guessed.** A deal reaches
a campaign only if the chain is unbroken. A per-campaign table that sums to
less than the total, without saying so, claims the campaigns produced all of
it; assigning the remainder to the nearest campaign tells a customer to spend
more on something that did not work.

**CAC is not computable here and is not claimed.** The only cost this platform
observes is its own AI spend. A figure built on that and labelled CAC would be
wrong by roughly the cost of a salesperson, in the flattering direction.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import time as clock
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.campaigns import scheduler
from apps.campaigns import services as campaign_services
from apps.campaigns.models import (
    ApprovalMode,
    Campaign,
    CampaignStatus,
    PersonalizeMode,
)
from apps.common.tenancy import tenant_context
from apps.companies import services as company_services
from apps.contacts import services as contact_services
from apps.messaging import inbound as inbound_services
from apps.messaging.inbound import Inbound
from apps.messaging.models import MailboxConnection, MailboxProvider, MailboxStatus
from apps.pipeline import services as pipeline_services
from apps.pipeline.defaults import ensure_default_pipeline
from apps.pipeline.models import Opportunity
from apps.revenue import attribution
from apps.revenue import services as revenue_services
from apps.revenue.models import (
    Customer,
    CustomerStatus,
    Deal,
    DealKind,
    DealStatus,
    RevenueEvent,
    RevenueKind,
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
def pipeline(organization: Any) -> Any:
    return ensure_default_pipeline(organization=organization)


@pytest.fixture
def won(organization: Any, pipeline: Any, person: Any) -> Opportunity:
    """A won opportunity carrying an estimate nobody has agreed to."""
    opportunity = pipeline_services.open_opportunity(
        organization=organization,
        company=person.company,
        person=person,
        value_minor=500_000,
        currency="USD",
    ).opportunity
    pipeline_services.close(opportunity=opportunity, won=True, reason="Signed.")
    opportunity.refresh_from_db()
    return opportunity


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


def campaign_reply(*, organization: Any, mailbox: Any, person: Any, name: str) -> Any:
    """A full chain: campaign sends, person replies, opportunity opens."""
    from apps.campaigns.models import Message

    with tenant_context(organization=organization):
        # Reused when the name is already taken, so a test can put two
        # people through the same campaign -- which is the normal case and
        # the one the ordering test needs.
        campaign = Campaign.objects.filter(name=name).first()
        if campaign is None:
            campaign = Campaign.objects.create(
                organization=organization,
                name=name,
                approval_mode=ApprovalMode.AUTOMATIC,
                personalize_mode=PersonalizeMode.NONE,
            )
            campaign.mailboxes.add(mailbox)
            campaign_services.add_step(campaign=campaign, subject="Hello", body="Saw the depot.")
        campaign_services.enroll(campaign=campaign, people=[person])
        when = workday()
        # Launching an already-running campaign is refused, which is right:
        # a second person enrolled into a live campaign is scheduled by the
        # scheduler, not by launching it again.
        if campaign.status != CampaignStatus.RUNNING:
            campaign_services.launch(campaign=campaign, now=when)
        else:
            scheduler.plan_campaign(campaign, now=when)
        message = Message.all_objects.filter(campaign=campaign, person=person).first()
        scheduler.send_one(message, now=when, provider=_Provider())
        message.refresh_from_db()

    row, created = inbound_services.record(
        mailbox=mailbox,
        inbound=Inbound(
            rfc_message_id=f"<reply-{name}@{person.email.split('@')[1]}>",
            from_address=message.to_address,
            subject=f"Re: {message.subject}",
            body="Tell me more.",
            in_reply_to=message.rfc_message_id,
            received_at=timezone.now(),
            source="imap",
        ),
    )
    assert created
    inbound_services.apply_effects(row)
    return campaign, Opportunity.all_objects.get(person=person)


# --------------------------------------------------------------------------- #
# An estimate is not an agreement
# --------------------------------------------------------------------------- #


def test_winning_an_opportunity_does_not_create_a_deal(organization: Any, won: Opportunity) -> None:
    """A deal is a financial record somebody is accountable for. Inventing
    one from a drag is how a revenue figure becomes untrustworthy in week
    one."""
    assert won.is_won
    assert Deal.all_objects.count() == 0
    assert Customer.all_objects.count() == 0


def test_a_won_opportunity_with_no_deal_is_shown_as_owed(
    organization: Any, won: Opportunity
) -> None:
    owed = list(revenue_services.opportunities_awaiting_a_deal(organization=organization))

    assert [row.pk for row in owed] == [won.pk]


def test_signing_requires_an_amount_rather_than_taking_the_estimate(
    organization: Any, won: Opportunity
) -> None:
    """The estimate is what the screen offers as a default, not what the
    code assumes."""
    with pytest.raises(revenue_services.RevenueError, match="estimate is not an agreement"):
        revenue_services.sign(
            organization=organization,
            company=won.company,
            opportunity=won,
            amount_minor=None,
            currency="USD",
        )


def test_the_agreed_amount_may_differ_from_the_estimate_and_both_are_kept(
    organization: Any, won: Opportunity
) -> None:
    """Showing both is how a team learns whether their forecasting works."""
    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=380_000,
        currency="USD",
    )

    assert signed.ok
    assert signed.deal.amount_minor == 380_000
    assert signed.deal.opportunity.value_minor == 500_000


def test_a_deal_needs_a_currency(organization: Any, won: Opportunity) -> None:
    with pytest.raises(revenue_services.RevenueError, match="not an amount on its own"):
        revenue_services.sign(
            organization=organization,
            company=won.company,
            opportunity=won,
            amount_minor=1,
            currency="",
        )


def test_a_deal_refuses_a_currency_the_platform_does_not_list(
    organization: Any, won: Opportunity
) -> None:
    with pytest.raises(revenue_services.RevenueError, match="not supported"):
        revenue_services.sign(
            organization=organization,
            company=won.company,
            opportunity=won,
            amount_minor=1,
            currency="NAIRA",
        )


def test_a_lower_case_currency_is_stored_in_capitals(organization: Any, won: Opportunity) -> None:
    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=400_000,
        currency="ngn",
    )
    assert signed.deal.currency == "NGN"


def test_signing_the_same_opportunity_twice_returns_the_first_deal(
    organization: Any, won: Opportunity
) -> None:
    """A second agreement with the same customer is a renewal with its own
    row, not a duplicate of the first."""
    first = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=380_000,
        currency="USD",
    )
    again = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=999_999,
        currency="USD",
    )

    assert again.deal.pk == first.deal.pk
    assert again.deal.amount_minor == 380_000
    assert "renewal" in again.reason
    assert Deal.all_objects.count() == 1


# --------------------------------------------------------------------------- #
# Customers
# --------------------------------------------------------------------------- #


def test_the_first_deal_makes_the_company_a_customer(organization: Any, won: Opportunity) -> None:
    """Created on a signature, not when somebody put the company on a
    board. A table of customers that includes prospects cannot be used for
    retention."""
    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=380_000,
        currency="USD",
    )

    assert signed.created_customer
    customer = Customer.all_objects.get()
    assert customer.company_id == won.company_id
    assert customer.is_active


def test_a_second_deal_does_not_make_a_second_customer(
    organization: Any, won: Opportunity, person: Any
) -> None:
    revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=380_000,
        currency="USD",
    )
    renewal = revenue_services.sign(
        organization=organization,
        company=won.company,
        amount_minor=400_000,
        currency="USD",
        kind=DealKind.RENEWAL,
    )

    assert not renewal.created_customer
    assert Customer.all_objects.count() == 1
    assert Deal.all_objects.count() == 2


def test_churning_keeps_the_row_and_closes_the_running_deals(
    organization: Any, won: Opportunity
) -> None:
    """Deleting it would make retention unmeasurable while making the
    numbers look better."""
    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=380_000,
        currency="USD",
    )

    revenue_services.churn(customer=signed.customer, reason="Budget cut.")

    signed.customer.refresh_from_db()
    signed.deal.refresh_from_db()
    assert signed.customer.status == CustomerStatus.CHURNED
    assert signed.customer.churn_reason == "Budget cut."
    assert signed.customer.churned_on is not None
    assert signed.deal.status == DealStatus.CANCELLED
    assert Customer.all_objects.count() == 1


def test_coming_back_does_not_move_the_anniversary(organization: Any, won: Opportunity) -> None:
    """ "How long have they been with us" is measured from the first
    signature."""
    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=380_000,
        currency="USD",
    )
    since = signed.customer.became_customer_on
    revenue_services.churn(customer=signed.customer)

    revenue_services.reactivate(customer=signed.customer)

    signed.customer.refresh_from_db()
    assert signed.customer.is_active
    assert signed.customer.became_customer_on == since
    assert signed.customer.churned_on is None


# --------------------------------------------------------------------------- #
# An agreement is not money received
# --------------------------------------------------------------------------- #


def test_a_signed_deal_has_no_recognised_revenue_until_money_moves(
    organization: Any, won: Opportunity
) -> None:
    """A signed annual contract is a commitment. Reporting it as this
    month's takings is the most flattering mistake a revenue screen can
    make, and the one a founder will believe."""
    revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=1_200_000,
        currency="USD",
        term_months=12,
    )

    built = attribution.report(organization=organization)

    assert [item.minor for item in built.total_booked] == [1_200_000]
    assert built.total_recognised == []


def test_booked_and_recognised_are_never_added(organization: Any, won: Opportunity) -> None:
    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=1_200_000,
        currency="USD",
        term_months=12,
    )
    revenue_services.record_revenue(deal=signed.deal, amount_minor=100_000)

    built = attribution.report(organization=organization)

    assert [item.minor for item in built.total_booked] == [1_200_000]
    assert [item.minor for item in built.total_recognised] == [100_000]


def test_an_invoice_is_not_money_received(organization: Any, won: Opportunity) -> None:
    """An invoice is a claim on somebody; cash is cash. Products that
    conflate them report revenue that later has to be taken back."""
    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=1_200_000,
        currency="USD",
    )
    invoice = revenue_services.record_revenue(
        deal=signed.deal, amount_minor=100_000, kind=RevenueKind.INVOICED
    )

    assert not invoice.is_recognised
    built = attribution.report(organization=organization)
    assert built.total_recognised == []


def test_a_refund_is_a_negative_row_rather_than_an_edit(
    organization: Any, won: Opportunity
) -> None:
    """The history still shows that money arrived and later went back,
    which is what somebody reconciling a disputed figure needs."""
    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=500_000,
        currency="USD",
    )
    payment = revenue_services.record_revenue(deal=signed.deal, amount_minor=200_000)
    revenue_services.record_revenue(deal=signed.deal, amount_minor=-50_000, kind=RevenueKind.REFUND)

    built = attribution.report(organization=organization)

    assert [item.minor for item in built.total_recognised] == [150_000]
    assert RevenueEvent.all_objects.count() == 2
    payment.refresh_from_db()
    assert payment.amount_minor == 200_000, "the original payment was edited"


def test_a_refund_given_as_a_positive_amount_is_refused(
    organization: Any, won: Opportunity
) -> None:
    """A mistyped sign turns money going out into revenue, which is the
    error most likely to survive review because the total looks healthier."""
    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=500_000,
        currency="USD",
    )

    with pytest.raises(revenue_services.RevenueError, match="negative amount"):
        revenue_services.record_revenue(
            deal=signed.deal, amount_minor=50_000, kind=RevenueKind.REFUND
        )


def test_the_database_refuses_a_wrongly_signed_row(organization: Any, won: Opportunity) -> None:
    """The service checks it and so does the constraint, because an import
    path could bypass the service."""
    from django.db import IntegrityError

    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=500_000,
        currency="USD",
    )

    with pytest.raises(IntegrityError), tenant_context(organization=organization):
        RevenueEvent.objects.create(
            organization=organization,
            deal=signed.deal,
            customer=signed.customer,
            kind=RevenueKind.REFUND,
            amount_minor=50_000,
            currency="USD",
        )


def test_importing_the_same_statement_twice_does_not_double_the_revenue(
    organization: Any, won: Opportunity
) -> None:
    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=500_000,
        currency="USD",
    )
    first = revenue_services.record_revenue(
        deal=signed.deal, amount_minor=200_000, reference="INV-001"
    )
    again = revenue_services.record_revenue(
        deal=signed.deal, amount_minor=200_000, reference="INV-001"
    )

    assert again.pk == first.pk
    assert RevenueEvent.all_objects.count() == 1


def test_a_one_off_has_no_monthly_figure(organization: Any, won: Opportunity) -> None:
    """A one-off payment is not monthly recurring revenue, and treating it
    as such reports a run rate that falls off a cliff next month."""
    one_off = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=500_000,
        currency="USD",
    ).deal
    annual = revenue_services.sign(
        organization=organization,
        company=won.company,
        amount_minor=1_200_000,
        currency="USD",
        term_months=12,
        kind=DealKind.EXPANSION,
    ).deal

    assert one_off.monthly_minor is None
    assert annual.monthly_minor == 100_000


# --------------------------------------------------------------------------- #
# The chain
# --------------------------------------------------------------------------- #


def test_a_full_chain_reaches_the_campaign(
    organization: Any, pipeline: Any, mailbox: Any, make_person: Any
) -> None:
    person = make_person("kwame@accraadworks.example")
    _campaign, opportunity = campaign_reply(
        organization=organization, mailbox=mailbox, person=person, name="Q4 haulage"
    )
    pipeline_services.close(opportunity=opportunity, won=True)
    signed = revenue_services.sign(
        organization=organization,
        company=person.company,
        opportunity=opportunity,
        amount_minor=400_000,
        currency="USD",
    )

    chain = attribution.chain_for(signed.deal)

    assert chain.attributed
    assert chain.campaign_name == "Q4 haulage"
    assert chain.opportunity_id == str(opportunity.public_id)
    assert chain.conversation_id
    assert not chain.broken_at


def test_a_deal_with_no_opportunity_names_that_break(organization: Any, person: Any) -> None:
    """Somebody recorded a deal outside the pipeline. That is a data-entry
    problem, and it reads differently from a conversation that started
    another way."""
    signed = revenue_services.sign(
        organization=organization,
        company=person.company,
        amount_minor=400_000,
        currency="USD",
    )

    chain = attribution.chain_for(signed.deal)

    assert not chain.attributed
    assert "not linked to an opportunity" in chain.broken_at


def test_a_deal_from_a_hand_added_opportunity_names_the_other_break(
    organization: Any, pipeline: Any, won: Opportunity
) -> None:
    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=400_000,
        currency="USD",
    )

    chain = attribution.chain_for(signed.deal)

    assert not chain.attributed
    assert "did not come from a campaign" in chain.broken_at


def test_a_meeting_appears_in_the_chain(
    organization: Any, pipeline: Any, mailbox: Any, make_person: Any, owner: Any
) -> None:
    """Section 46's chain names a meeting between the conversation and the
    opportunity."""
    from datetime import time as clock_

    from apps.meetings import services as meeting_services
    from apps.meetings.models import BookingLink

    person = make_person("kwame@accraadworks.example")
    _campaign, opportunity = campaign_reply(
        organization=organization, mailbox=mailbox, person=person, name="Q4"
    )
    with tenant_context(organization=organization):
        link = BookingLink.objects.create(
            organization=organization,
            owner=owner,
            title="Intro",
            slug="intro",
            duration_minutes=30,
            buffer_minutes=0,
            min_notice_hours=0,
            max_days_ahead=30,
            timezone_name="UTC",
            available_days=[0, 1, 2, 3, 4, 5, 6],
            available_from=clock_(0, 0),
            available_to=clock_(23, 0),
        )
    booked = meeting_services.book(
        link=link,
        starts_at=(timezone.now() + timedelta(days=2)).replace(
            hour=10, minute=0, second=0, microsecond=0
        ),
        guest_email=person.email,
    )
    assert booked.ok

    pipeline_services.close(opportunity=opportunity, won=True)
    signed = revenue_services.sign(
        organization=organization,
        company=person.company,
        opportunity=opportunity,
        amount_minor=400_000,
        currency="USD",
    )

    chain = attribution.chain_for(signed.deal)

    assert chain.meeting_id == str(booked.meeting.public_id)
    assert chain.attributed


# --------------------------------------------------------------------------- #
# Unattributed revenue is named
# --------------------------------------------------------------------------- #


def test_unattributed_revenue_is_a_row_rather_than_a_silence(
    organization: Any, pipeline: Any, mailbox: Any, make_person: Any
) -> None:
    """A per-campaign table that sums to less than total revenue, without
    saying so, implies the campaigns produced all of it."""
    from_campaign = make_person("kwame@accraadworks.example")
    walked_in = make_person("walkin@elsewhere.example", name="Ada Inbound")

    _campaign, opportunity = campaign_reply(
        organization=organization, mailbox=mailbox, person=from_campaign, name="Q4"
    )
    pipeline_services.close(opportunity=opportunity, won=True)
    revenue_services.sign(
        organization=organization,
        company=from_campaign.company,
        opportunity=opportunity,
        amount_minor=400_000,
        currency="USD",
    )
    revenue_services.sign(
        organization=organization,
        company=walked_in.company,
        amount_minor=600_000,
        currency="USD",
    )

    built = attribution.report(organization=organization)

    assert len(built.campaigns) == 1
    assert [item.minor for item in built.campaigns[0].booked] == [400_000]
    assert built.unattributed.deals == 1
    assert [item.minor for item in built.unattributed.booked] == [600_000]
    assert not built.accounts_for_everything
    # The per-campaign rows plus the unattributed row are the whole total.
    assert [item.minor for item in built.total_booked] == [1_000_000]


def test_the_report_says_when_it_accounts_for_everything(
    organization: Any, pipeline: Any, mailbox: Any, make_person: Any
) -> None:
    person = make_person("kwame@accraadworks.example")
    _campaign, opportunity = campaign_reply(
        organization=organization, mailbox=mailbox, person=person, name="Q4"
    )
    pipeline_services.close(opportunity=opportunity, won=True)
    revenue_services.sign(
        organization=organization,
        company=person.company,
        opportunity=opportunity,
        amount_minor=400_000,
        currency="USD",
    )

    built = attribution.report(organization=organization)

    assert built.accounts_for_everything
    assert built.unattributed.deals == 0


def test_the_attribution_model_is_named_in_the_report(organization: Any) -> None:
    """Nobody should read a number as multi-touch when it is not."""
    built = attribution.report(organization=organization)

    assert "first touch" in built.model
    assert built.as_dict()["model"] == attribution.MODEL


def test_revenue_in_two_currencies_is_never_merged(organization: Any, make_person: Any) -> None:
    naira = make_person("naira@lagos.example")
    dollars = make_person("dollars@accra.example")
    for who, minor, currency in ((naira, 40_000_000, "NGN"), (dollars, 40_000, "USD")):
        signed = revenue_services.sign(
            organization=organization,
            company=who.company,
            amount_minor=minor,
            currency=currency,
        )
        revenue_services.record_revenue(deal=signed.deal, amount_minor=minor // 2)

    built = attribution.report(organization=organization)
    booked = {item.currency: item.minor for item in built.total_booked}
    recognised = {item.currency: item.minor for item in built.total_recognised}

    assert booked == {"NGN": 40_000_000, "USD": 40_000}
    assert recognised == {"NGN": 20_000_000, "USD": 20_000}
    assert len(built.total_booked) == 2, "the currencies were merged into one number"


def test_campaigns_are_ordered_by_money_not_by_deal_count(
    organization: Any, pipeline: Any, mailbox: Any, make_person: Any
) -> None:
    """Section 8.8 forbids volume leading a revenue table."""
    big = make_person("big@one.example", name="Big Co")
    small_a = make_person("a@two.example", name="Small A")
    small_b = make_person("b@three.example", name="Small B")

    for person, name, amount in (
        (big, "One big deal", 900_000),
        (small_a, "Many small", 50_000),
        (small_b, "Many small", 50_000),
    ):
        _campaign, opportunity = campaign_reply(
            organization=organization, mailbox=mailbox, person=person, name=name
        )
        pipeline_services.close(opportunity=opportunity, won=True)
        signed = revenue_services.sign(
            organization=organization,
            company=person.company,
            opportunity=opportunity,
            amount_minor=amount,
            currency="USD",
        )
        revenue_services.record_revenue(deal=signed.deal, amount_minor=amount)

    built = attribution.report(organization=organization)

    assert built.campaigns[0].campaign_name == "One big deal"
    assert built.campaigns[0].deals == 1
    assert built.campaigns[1].deals == 2


# --------------------------------------------------------------------------- #
# Cost: what the platform knows, and what it does not
# --------------------------------------------------------------------------- #


def test_the_cost_basis_is_never_complete_and_says_what_it_excludes(
    organization: Any,
) -> None:
    """A figure built on AI spend alone and labelled CAC would be wrong by
    roughly the cost of a salesperson, in the flattering direction."""
    basis = attribution.CostBasis()

    assert not basis.complete
    assert "salaries and commission" in basis.excludes
    assert "advertising spend" in basis.excludes
    assert "floor rather than a cost" in basis.caveat


def test_spend_per_customer_is_undefined_with_no_customers(organization: Any) -> None:
    """Showing the whole spend as the cost of acquiring nobody is a number
    that means nothing."""
    built = attribution.report(organization=organization)

    assert built.customers == 0
    assert built.spend_per_customer() == []


def test_spend_per_customer_divides_what_the_platform_actually_spent(
    organization: Any, won: Opportunity
) -> None:
    from apps.billing.models import UsageRecord

    with tenant_context(organization=organization):
        UsageRecord.objects.create(
            organization=organization,
            metric="ai.tokens",
            quantity=1000,
            estimated_cost_minor=800,
            currency="USD",
            occurred_at=timezone.now(),
        )
    revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=400_000,
        currency="USD",
    )

    built = attribution.report(organization=organization)

    assert [item.minor for item in built.platform_spend] == [800]
    assert [item.minor for item in built.spend_per_customer()] == [800]


def test_a_ratio_is_only_computed_within_one_currency(organization: Any, make_person: Any) -> None:
    """A ratio of naira revenue to dollar spend is not a ratio."""
    from apps.billing.models import UsageRecord

    with tenant_context(organization=organization):
        UsageRecord.objects.create(
            organization=organization,
            metric="ai.tokens",
            quantity=1000,
            estimated_cost_minor=1_000,
            currency="USD",
            occurred_at=timezone.now(),
        )
    naira = make_person("naira@lagos.example")
    signed = revenue_services.sign(
        organization=organization,
        company=naira.company,
        amount_minor=40_000_000,
        currency="NGN",
    )
    revenue_services.record_revenue(deal=signed.deal, amount_minor=40_000_000)

    ratios = attribution.report(organization=organization).return_on_platform_spend()

    assert "NGN" not in ratios, "naira revenue was divided by dollar spend"


def test_the_report_carries_the_basis_so_a_screen_cannot_drop_it(
    organization: Any,
) -> None:
    body = attribution.report(organization=organization).as_dict()

    assert body["cost"]["basis"]["complete"] is False
    assert body["cost"]["basis"]["excludes"]
    assert "caveat" in body["cost"]["basis"]


# --------------------------------------------------------------------------- #
# The experiment report's last column
# --------------------------------------------------------------------------- #


def test_a_signed_deal_makes_the_paid_column_measurable(
    organization: Any, pipeline: Any, mailbox: Any, make_person: Any
) -> None:
    from apps.campaigns import experiments

    assert experiments.available_outcomes()["paid"] is False

    person = make_person("kwame@accraadworks.example")
    _campaign, opportunity = campaign_reply(
        organization=organization, mailbox=mailbox, person=person, name="Q4"
    )
    pipeline_services.close(opportunity=opportunity, won=True)
    revenue_services.sign(
        organization=organization,
        company=person.company,
        opportunity=opportunity,
        amount_minor=400_000,
        currency="USD",
    )

    report = experiments.results(organization=organization)
    assert report.available["paid"] is True
    assert sum(arm.paid or 0 for arm in report.arms) == 1


def test_every_outcome_column_now_has_a_source(
    organization: Any, pipeline: Any, mailbox: Any, make_person: Any
) -> None:
    """Phase 4 closes the last one. The machinery that reports an outcome
    as unavailable stays, because an organization with no deals still has
    no source and a zero there would say "nothing converted"."""
    from apps.campaigns import experiments

    person = make_person("kwame@accraadworks.example")
    _campaign, opportunity = campaign_reply(
        organization=organization, mailbox=mailbox, person=person, name="Q4"
    )
    pipeline_services.move(opportunity=opportunity, to_stage=pipeline.stages.get(name="Qualified"))
    pipeline_services.close(opportunity=opportunity, won=True)
    revenue_services.sign(
        organization=organization,
        company=person.company,
        opportunity=opportunity,
        amount_minor=400_000,
        currency="USD",
    )

    available = experiments.available_outcomes()

    assert available["replied"] is True
    assert available["qualified"] is True
    assert available["paid"] is True
    # `demo` needs a meeting, which this chain has none of -- and it
    # reports unavailable rather than zero, which is the whole point.
    assert available["demo"] is False


# --------------------------------------------------------------------------- #
# The API
# --------------------------------------------------------------------------- #


def test_the_revenue_report_answers_section_46s_question(
    auth_client: Any,
    owner: Any,
    organization: Any,
    pipeline: Any,
    mailbox: Any,
    make_person: Any,
) -> None:
    person = make_person("kwame@accraadworks.example")
    walked_in = make_person("walkin@elsewhere.example", name="Ada Inbound")
    _campaign, opportunity = campaign_reply(
        organization=organization, mailbox=mailbox, person=person, name="Q4 haulage"
    )
    pipeline_services.close(opportunity=opportunity, won=True)
    signed = revenue_services.sign(
        organization=organization,
        company=person.company,
        opportunity=opportunity,
        amount_minor=400_000,
        currency="USD",
    )
    revenue_services.record_revenue(deal=signed.deal, amount_minor=100_000)
    revenue_services.sign(
        organization=organization,
        company=walked_in.company,
        amount_minor=600_000,
        currency="USD",
    )

    client = auth_client(owner, organization)
    body = client.get("/api/v1/revenue/report").json()

    assert body["campaigns"][0]["campaign_name"] == "Q4 haulage"
    assert body["campaigns"][0]["recognised"] == [{"currency": "USD", "minor": 100_000}]
    assert body["unattributed"]["deals"] == 1
    assert body["accounts_for_everything"] is False
    assert "first touch" in body["model"]
    assert body["cost"]["basis"]["complete"] is False


def test_creating_a_deal_through_the_api_requires_an_amount(
    auth_client: Any, owner: Any, organization: Any, won: Opportunity
) -> None:
    client = auth_client(owner, organization)

    response = client.post(
        "/api/v1/deals",
        {"opportunity": str(won.public_id), "currency": "USD"},
        format="json",
    )

    assert response.status_code == 400
    assert "estimate is not an agreement" in str(response.json())


def test_creating_a_deal_through_the_api_makes_a_customer(
    auth_client: Any, owner: Any, organization: Any, won: Opportunity
) -> None:
    client = auth_client(owner, organization)

    response = client.post(
        "/api/v1/deals",
        {
            "opportunity": str(won.public_id),
            "amount_minor": 380_000,
            "currency": "USD",
            "name": "Annual plan",
        },
        format="json",
    )

    assert response.status_code == 201
    assert response.json()["amount_minor"] == 380_000
    # Returned beside it, so a team can see how their forecasting is doing.
    assert response.json()["opportunity_estimate_minor"] == 500_000
    assert Customer.all_objects.count() == 1


def test_the_awaiting_endpoint_lists_won_opportunities_with_no_deal(
    auth_client: Any, owner: Any, organization: Any, won: Opportunity
) -> None:
    client = auth_client(owner, organization)

    before = client.get("/api/v1/deals/awaiting").json()
    revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=1,
        currency="USD",
    )
    after = client.get("/api/v1/deals/awaiting").json()

    assert len(before) == 1
    assert after == []


def test_recording_revenue_through_the_api_appends(
    auth_client: Any, owner: Any, organization: Any, won: Opportunity
) -> None:
    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=500_000,
        currency="USD",
    )
    client = auth_client(owner, organization)

    paid = client.post(
        f"/api/v1/deals/{signed.deal.public_id}/revenue",
        {"amount_minor": 200_000, "reference": "INV-9"},
        format="json",
    )
    refunded = client.post(
        f"/api/v1/deals/{signed.deal.public_id}/revenue",
        {"amount_minor": 50_000, "kind": "refund"},
        format="json",
    )
    listed = client.get(f"/api/v1/deals/{signed.deal.public_id}/revenue").json()

    assert paid.status_code == 201
    assert paid.json()["is_recognised"] is True
    assert refunded.status_code == 400, "a positive refund was accepted"
    assert len(listed) == 1


def test_the_chain_endpoint_names_where_it_broke(
    auth_client: Any, owner: Any, organization: Any, won: Opportunity
) -> None:
    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=400_000,
        currency="USD",
    )
    client = auth_client(owner, organization)

    body = client.get(f"/api/v1/deals/{signed.deal.public_id}/chain").json()

    assert body["attributed"] is False
    assert "did not come from a campaign" in body["broken_at"]
    assert body["opportunity_id"] == str(won.public_id)


def test_a_viewer_can_read_revenue_and_not_record_it(
    auth_client: Any, make_member: Any, organization: Any, won: Opportunity
) -> None:
    from apps.organizations.roles import Role

    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=400_000,
        currency="USD",
    )
    member = make_member(organization=organization, role=Role.VIEWER)
    client = auth_client(member.user, organization)

    readable = client.get("/api/v1/deals")
    written = client.post(
        f"/api/v1/deals/{signed.deal.public_id}/revenue",
        {"amount_minor": 1_000_000},
        format="json",
    )

    assert readable.status_code == 200
    assert written.status_code == 403


@pytest.mark.tenancy
def test_one_organization_cannot_see_another_ones_revenue(
    auth_client: Any, organization: Any, other_organization: Any, won: Opportunity
) -> None:
    signed = revenue_services.sign(
        organization=organization,
        company=won.company,
        opportunity=won,
        amount_minor=400_000,
        currency="USD",
    )
    client = auth_client(other_organization.created_by, other_organization)

    deals = client.get("/api/v1/deals")
    customers = client.get("/api/v1/customers")
    report = client.get("/api/v1/revenue/report").json()
    chain = client.get(f"/api/v1/deals/{signed.deal.public_id}/chain")

    assert deals.json()["count"] == 0
    assert customers.json()["count"] == 0
    assert report["totals"]["booked"] == []
    assert chain.status_code == 404
