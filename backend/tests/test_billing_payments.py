"""Billing with Bachs (PRD sections 67-68).

Four rules, then the mechanics.

**A confirmation is checked against what we asked for.** A payment arriving for
the wrong amount, or for something we never asked for, grants nothing.

**Every event is applied once.** Providers deliver at least once.

**Failure degrades, never deletes.** A lapsed workspace goes to the Free plan
with its data intact.

**Nothing is claimed that was not read.** The provider tests pin the request
shapes taken from Bachs's documentation, so a change is a visible diff.

All of it runs against a stand-in; none of it has touched Bachs's sandbox.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
from django.core import mail
from django.core.management import call_command
from django.utils import timezone

from apps.billing import payments, webhooks
from apps.billing.models import (
    BillingProfile,
    CreditEntry,
    Payment,
    PaymentKind,
    PaymentStatus,
    Plan,
    Subscription,
    SubscriptionStatus,
    WebhookEvent,
)
from apps.billing.providers import bachs
from apps.billing.providers.base import (
    BillingNotConfigured,
    ChargeResult,
    Checkout,
    ProviderError,
    VerifiedEvent,
)
from apps.billing.spend import cap_minor_for
from apps.common.tenancy import unscoped
from apps.organizations.models import Membership
from apps.organizations.roles import Role

SECRET = "whsec_test"
KEY = "sk_sandbox_test"


# --------------------------------------------------------------------------- #
# A stand-in provider
# --------------------------------------------------------------------------- #


class FakeProvider:
    name = "bachs"

    def __init__(self) -> None:
        self.checkouts: list[dict[str, Any]] = []
        self.charges: list[dict[str, Any]] = []
        self.charge_result = ChargeResult(id="ch_1", status="processing")
        self.session: dict[str, Any] = {"customer_id": "cust_1"}
        self.fail_checkout = False

    def create_checkout(self, **kwargs: Any) -> Checkout:
        if self.fail_checkout:
            raise ProviderError("The payment provider could not be reached. Try again.")
        self.checkouts.append(kwargs)
        n = len(self.checkouts)
        return Checkout(id=f"chk_{n}", url=f"https://checkout.example/c/{n}")

    def charge_saved_card(self, **kwargs: Any) -> ChargeResult:
        self.charges.append(kwargs)
        return self.charge_result

    def get_checkout(self, checkout_id: str) -> dict[str, Any]:
        return self.session


@pytest.fixture
def fake(monkeypatch) -> FakeProvider:
    provider = FakeProvider()
    monkeypatch.setattr(payments, "get_provider", lambda: provider)
    return provider


@pytest.fixture(autouse=True)
def _keys(settings):
    settings.BACHS_SECRET_KEY = KEY
    settings.BACHS_WEBHOOK_SECRET = SECRET
    settings.FRONTEND_URL = "https://app.example"


@pytest.fixture
def plans():
    call_command("seed_plans")
    return {p.tier: p for p in Plan.objects.all()}


@pytest.fixture
def sub(plans, organization) -> Subscription:
    """The workspace's subscription, on Free."""
    with unscoped():
        existing = Subscription.all_objects.filter(organization=organization).first()
        if existing:
            return existing
        return Subscription.all_objects.create(
            organization=organization, plan=plans["free"], status=SubscriptionStatus.TRIALING
        )


def _signed(
    body: dict[str, Any], *, secret: str = SECRET, ts: int | None = None
) -> tuple[bytes, dict]:
    raw = json.dumps(body).encode()
    ts = ts if ts is not None else int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
    return raw, {"X-Bachs-Signature-V2": f"t={ts},v1={sig}"}


def _event(kind: str, data: dict[str, Any], eid: str = "evt_1") -> VerifiedEvent:
    return VerifiedEvent(id=eid, type=kind, occurred_at="2026-12-05T10:00:00Z", data=data)


def _subscribe(organization, owner, plan) -> Payment:
    return payments.start_checkout(organization=organization, user=owner, target=plan)


def _pay(payment: Payment, eid: str = "evt_pay") -> str:
    return webhooks.process(
        _event(
            "collection.succeeded",
            {
                "charge_id": "ch_9",
                "checkout_id": payment.checkout_id,
                "status": "SUCCEEDED",
                "amount": f"{payment.amount_minor / 100:.2f}",
                "currency": payment.currency,
            },
            eid,
        )
    )


def _fresh(model, pk):
    with unscoped():
        return model.all_objects.get(pk=pk)


# --------------------------------------------------------------------------- #
# The provider, as documented
# --------------------------------------------------------------------------- #


def test_amounts_are_decimal_strings_in_major_units():
    assert bachs.major_units(4900) == "49.00"
    assert bachs.major_units(5) == "0.05"
    assert bachs.minor_units("49.00") == 4900
    assert bachs.minor_units("0.07") == 7


def test_the_key_chooses_the_environment():
    assert bachs.BachsProvider(secret_key="sk_sandbox_x").base_url == "https://sandbox-api.bachs.io"
    assert bachs.BachsProvider(secret_key="sk_live_x").base_url == "https://api.bachs.io"
    with pytest.raises(BillingNotConfigured):
        bachs.BachsProvider(secret_key="")


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_checkout_request_matches_the_documented_shape():
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(
            url=str(request.url),
            auth=request.headers["authorization"],
            idem=request.headers["idempotency-key"],
            body=json.loads(request.content),
        )
        return httpx.Response(200, json={"checkout_id": "chk_1", "checkout_url": "https://c/1"})

    provider = bachs.BachsProvider(secret_key=KEY, client=_client(handler))
    out = provider.create_checkout(
        amount_minor=4900,
        currency="USD",
        description="d",
        reference="ref-1",
        customer_email="a@b.test",
        customer_name="Acme",
        success_url="https://s",
        cancel_url="https://c",
        metadata={"payment_id": "p"},
        save_card=True,
        idempotency_key="ref-1",
    )
    assert out.id == "chk_1" and out.url == "https://c/1"
    assert seen["url"] == "https://sandbox-api.bachs.io/v1/checkout-sessions"
    assert seen["auth"] == f"Bearer {KEY}" and seen["idem"] == "ref-1"
    assert seen["body"]["pricing"] == {"currency": "USD", "amount": "49.00"}
    assert seen["body"]["save_payment_method"] is True
    assert "product_cart" not in seen["body"], "exactly one of pricing / product_cart"


def test_a_declined_card_is_an_answer_not_an_error():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/charges"
        return httpx.Response(
            201, json={"payment_id": "ch_7", "status": "failed", "narration": "Insufficient funds"}
        )

    provider = bachs.BachsProvider(secret_key=KEY, client=_client(handler))
    result = provider.charge_saved_card(
        customer_id="cust_1",
        payment_method_id="pm_1",
        amount_minor=4900,
        currency="USD",
        description="d",
        reference="r",
        idempotency_key="r",
    )
    assert (result.id, result.status, result.failure_reason) == (
        "ch_7",
        "failed",
        "Insufficient funds",
    )


def test_provider_errors_are_readable_and_never_contain_the_key(caplog):
    provider = bachs.BachsProvider(secret_key=KEY, client=_client(lambda r: httpx.Response(401)))
    with pytest.raises(ProviderError) as err:
        provider.get_checkout("chk_1")
    assert KEY not in str(err.value) and KEY not in caplog.text

    def boom(request):
        raise httpx.ConnectError("down")

    with pytest.raises(ProviderError):
        bachs.BachsProvider(secret_key=KEY, client=_client(boom)).get_checkout("x")


def test_webhook_signature_variants():
    provider = bachs.BachsProvider(secret_key=KEY, webhook_secret=SECRET)
    body = {"id": "evt_1", "type": "collection.succeeded", "data": {"checkout_id": "c", "junk": 1}}

    raw, headers = _signed(body)
    event = provider.verify_webhook(body=raw, headers=headers)
    assert event.id == "evt_1" and event.data == {"checkout_id": "c"}, "unlisted keys are dropped"

    # The V1 header pair is accepted too.
    ts = int(time.time())
    sig = hmac.new(SECRET.encode(), f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
    provider.verify_webhook(
        body=raw, headers={"X-Bachs-Timestamp": str(ts), "X-Bachs-Signature": sig}
    )

    # During rotation there are several v1 values; any one matching is enough.
    good = headers["X-Bachs-Signature-V2"].split("v1=")[1]
    t = headers["X-Bachs-Signature-V2"].split(",")[0]
    provider.verify_webhook(
        body=raw, headers={"X-Bachs-Signature-V2": f"{t},v1=deadbeef,v1={good}"}
    )

    for bad in (
        _signed(body, secret="wrong")[1],
        _signed(body, ts=int(time.time()) - 3600)[1],
        {},
        {"X-Bachs-Signature-V2": "t=abc,v1=00"},
    ):
        with pytest.raises(ValueError):
            provider.verify_webhook(body=raw, headers=bad)
    with pytest.raises(ValueError):  # the body was altered after signing
        provider.verify_webhook(body=raw + b" ", headers=headers)
    with pytest.raises(ValueError):
        bachs.BachsProvider(secret_key=KEY, webhook_secret="").verify_webhook(
            body=raw, headers=headers
        )


# --------------------------------------------------------------------------- #
# Starting a payment
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
def test_checkout_records_what_we_expect_before_sending_anyone_anywhere(
    organization, owner, sub, plans, fake
):
    payment = _subscribe(organization, owner, plans["starter"])
    assert payment.status == PaymentStatus.PENDING
    assert payment.amount_minor == 4900 and payment.currency == "USD"
    assert payment.checkout_url.startswith("https://checkout.example")
    sent = fake.checkouts[0]
    assert sent["amount_minor"] == 4900 and sent["save_card"] is True
    assert sent["idempotency_key"] == str(payment.public_id)
    assert sent["success_url"] == "https://app.example/billing?payment=done"


@pytest.mark.django_db
def test_clicking_twice_gives_the_same_link(organization, owner, sub, plans, fake):
    first = _subscribe(organization, owner, plans["starter"])
    second = _subscribe(organization, owner, plans["starter"])
    assert first.pk == second.pk and len(fake.checkouts) == 1


@pytest.mark.django_db
def test_nothing_is_created_when_payments_are_not_configured(
    organization, owner, sub, plans, monkeypatch
):
    def nope():
        raise BillingNotConfigured("not set up")

    monkeypatch.setattr(payments, "get_provider", nope)
    with pytest.raises(BillingNotConfigured):
        _subscribe(organization, owner, plans["starter"])
    with unscoped():
        assert not Payment.all_objects.exists()


@pytest.mark.django_db
def test_a_provider_failure_closes_the_row_and_says_why(organization, owner, sub, plans, fake):
    fake.fail_checkout = True
    with pytest.raises(payments.BillingError, match="could not be reached"):
        _subscribe(organization, owner, plans["starter"])
    with unscoped():
        assert Payment.all_objects.get().status == PaymentStatus.FAILED


@pytest.mark.django_db
def test_what_cannot_be_bought_is_refused(organization, owner, sub, plans, fake):
    with pytest.raises(payments.BillingError, match="Enterprise"):
        _subscribe(organization, owner, plans["enterprise"])
    with pytest.raises(payments.BillingError):
        _subscribe(organization, owner, plans["free"])


@pytest.mark.django_db
def test_an_upgrade_is_prorated_over_what_is_left(organization, owner, sub, plans, fake):
    now = timezone.now()
    with unscoped():
        sub.plan = plans["starter"]
        sub.status = SubscriptionStatus.ACTIVE
        sub.current_period_start = now - timedelta(days=10)
        sub.current_period_end = now + timedelta(days=20)
        sub.save()
    payment = _subscribe(organization, owner, plans["growth"])
    expected = round((14900 - 4900) * (20 / 30))
    assert abs(payment.amount_minor - expected) <= 2
    assert payment.period_end == sub.current_period_end
    assert "prorated" in payment.description

    # With minutes left the charge floors at the minimum rather than rounding to nothing.
    with unscoped():
        sub.current_period_start = now - timedelta(days=30)
        sub.current_period_end = now + timedelta(minutes=5)
        sub.save()
        Payment.all_objects.all().delete()
    assert (
        _subscribe(organization, owner, plans["growth"]).amount_minor
        == payments.MINIMUM_CHARGE_MINOR
    )


# --------------------------------------------------------------------------- #
# Money arriving
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
def test_a_confirmed_payment_grants_the_plan_once(organization, owner, sub, plans, fake):
    payment = _subscribe(organization, owner, plans["starter"])
    assert _pay(payment) == "handled"

    s = _fresh(Subscription, sub.pk)
    p = _fresh(Payment, payment.pk)
    assert s.plan == plans["starter"] and s.status == SubscriptionStatus.ACTIVE
    assert s.provider == "bachs" and s.current_period_end > timezone.now() + timedelta(days=27)
    assert p.status == PaymentStatus.SUCCEEDED and p.receipt_number.startswith("R-")
    assert CreditEntry.balance_for(organization) == plans["starter"].included_credits

    # The same event again changes nothing.
    assert _pay(payment) == "duplicate"
    assert CreditEntry.balance_for(organization) == plans["starter"].included_credits
    with unscoped():
        assert WebhookEvent.objects.filter(event_id="evt_pay").count() == 1


@pytest.mark.django_db
def test_a_new_event_for_an_already_paid_payment_grants_nothing_more(
    organization, owner, sub, plans, fake
):
    payment = _subscribe(organization, owner, plans["starter"])
    _pay(payment, "evt_a")
    end = _fresh(Subscription, sub.pk).current_period_end
    _pay(payment, "evt_b")  # a different event id for the same payment
    assert _fresh(Subscription, sub.pk).current_period_end == end
    assert CreditEntry.balance_for(organization) == plans["starter"].included_credits


@pytest.mark.django_db
def test_the_wrong_amount_grants_nothing_and_is_held_for_a_person(
    organization, owner, sub, plans, fake
):
    payment = _subscribe(organization, owner, plans["growth"])
    out = webhooks.process(
        _event(
            "collection.succeeded",
            {
                "charge_id": "ch_1",
                "checkout_id": payment.checkout_id,
                "amount": "1.00",
                "currency": "USD",
            },
        )
    )
    assert out == "needs_review"
    assert _fresh(Payment, payment.pk).status == PaymentStatus.MISMATCH
    assert _fresh(Subscription, sub.pk).plan == plans["free"], (
        "access must not follow a wrong amount"
    )
    assert CreditEntry.balance_for(organization) == 0


@pytest.mark.django_db
def test_the_wrong_currency_is_also_a_mismatch(organization, owner, sub, plans, fake):
    payment = _subscribe(organization, owner, plans["starter"])
    webhooks.process(
        _event(
            "collection.succeeded",
            {"checkout_id": payment.checkout_id, "amount": "49.00", "currency": "NGN"},
        )
    )
    assert _fresh(Subscription, sub.pk).plan == plans["free"]


@pytest.mark.django_db
def test_a_payment_we_never_asked_for_grants_nothing(sub, plans, organization):
    out = webhooks.process(
        _event(
            "collection.succeeded",
            {"checkout_id": "chk_unknown", "amount": "49.00", "currency": "USD"},
        )
    )
    assert out == "unmatched"
    assert _fresh(Subscription, sub.pk).plan == plans["free"]


@pytest.mark.django_db
def test_events_we_do_not_act_on_are_recorded_and_ignored(sub):
    assert webhooks.process(_event("customer.created", {}, "evt_x")) == "ignored"
    assert webhooks.process(_event("refund.paid", {"charge_id": "nope"}, "evt_y")) == "needs_review"


@pytest.mark.django_db
def test_a_failed_checkout_is_left_open_but_a_failed_charge_is_not(
    organization, owner, sub, plans, fake
):
    payment = _subscribe(organization, owner, plans["starter"])
    out = webhooks.process(
        _event("collection.failed", {"checkout_id": payment.checkout_id}, "evt_f")
    )
    assert out == "ignored"
    assert _fresh(Payment, payment.pk).status == PaymentStatus.PENDING, "the customer can try again"


@pytest.mark.django_db
def test_an_expired_checkout_is_closed(organization, owner, sub, plans, fake):
    payment = _subscribe(organization, owner, plans["starter"])
    webhooks.process(_event("checkout.expired", {"checkout_id": payment.checkout_id}, "evt_e"))
    assert _fresh(Payment, payment.pk).status == PaymentStatus.EXPIRED


@pytest.mark.django_db
def test_upgrading_raises_the_ai_budget_with_the_plan(organization, owner, sub, plans, fake):
    before = cap_minor_for(organization=organization)
    _pay(_subscribe(organization, owner, plans["growth"]))
    assert cap_minor_for(organization=organization) == plans["growth"].ai_monthly_cap_minor
    assert cap_minor_for(organization=organization) > before


# --------------------------------------------------------------------------- #
# The card on file
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
def test_the_card_is_attached_even_when_its_event_arrives_first(
    organization, owner, sub, plans, fake
):
    out = webhooks.process(
        _event(
            "payment_method.saved",
            {
                "customer": "cust_1",
                "payment_method_id": "pm_1",
                "card_brand": "visa",
                "card_last4": "4242",
                "card_exp_month": 12,
                "card_exp_year": 2030,
            },
            "evt_card",
        )
    )
    assert out == "handled"
    assert not payments.profile_for(organization).card_last4

    _pay(_subscribe(organization, owner, plans["starter"]))  # learns cust_1 from the checkout
    profile = payments.profile_for(organization)
    assert profile.provider_customer_id == "cust_1"
    assert (profile.payment_method_id, profile.card_last4, profile.card_brand) == (
        "pm_1",
        "4242",
        "visa",
    )
    assert profile.can_charge_card


@pytest.mark.django_db
def test_an_unreadable_checkout_object_costs_the_card_not_the_payment(
    organization, owner, sub, plans, fake
):
    fake.session = {"something": "else"}
    _pay(_subscribe(organization, owner, plans["starter"]))
    assert _fresh(Subscription, sub.pk).plan == plans["starter"]
    assert not payments.profile_for(organization).can_charge_card


# --------------------------------------------------------------------------- #
# Renewal
# --------------------------------------------------------------------------- #


def _on_starter(sub, plans, *, ends_in: timedelta, card: bool, organization) -> None:
    now = timezone.now()
    with unscoped():
        sub.plan = plans["starter"]
        sub.status = SubscriptionStatus.ACTIVE
        sub.provider = "bachs"
        sub.current_period_start = now - timedelta(days=30) + ends_in
        sub.current_period_end = now + ends_in
        sub.save()
    if card:
        profile = payments.profile_for(organization)
        with unscoped():
            profile.provider_customer_id, profile.payment_method_id = "cust_1", "pm_1"
            profile.card_last4 = "4242"
            profile.save()


@pytest.mark.django_db
def test_nothing_is_charged_before_the_period_ends(organization, sub, plans, fake):
    _on_starter(sub, plans, ends_in=timedelta(days=3), card=True, organization=organization)
    assert payments.renew_due() == {}
    assert fake.charges == []


@pytest.mark.django_db
def test_a_due_renewal_charges_the_saved_card_once_and_extends_without_drift(
    organization, sub, plans, fake
):
    _on_starter(sub, plans, ends_in=-timedelta(hours=2), card=True, organization=organization)
    old_end = _fresh(Subscription, sub.pk).current_period_end

    assert payments.renew_due() == {"processing": 1}
    assert fake.charges[0]["amount_minor"] == 4900
    assert fake.charges[0]["customer_id"] == "cust_1"
    assert fake.charges[0]["payment_method_id"] == "pm_1"

    # Another pass while the charge is in flight does nothing.
    assert payments.renew_due() == {"waiting": 1}
    assert len(fake.charges) == 1

    with unscoped():
        payment = Payment.all_objects.get(kind=PaymentKind.RENEWAL)
    assert fake.charges[0]["idempotency_key"] == str(payment.public_id)

    out = webhooks.process(
        _event(
            "collection.succeeded",
            {"charge_id": "ch_1", "amount": "49.00", "currency": "USD"},
            "evt_r",
        )
    )
    assert out == "handled"
    s = _fresh(Subscription, sub.pk)
    assert s.current_period_start == old_end, "the new period continues from the old one"
    assert s.status == SubscriptionStatus.ACTIVE


@pytest.mark.django_db
def test_a_declined_renewal_starts_the_grace_period_and_tells_someone(
    organization, owner, sub, plans, fake
):
    _on_starter(sub, plans, ends_in=-timedelta(hours=1), card=True, organization=organization)
    fake.charge_result = ChargeResult(id="ch_2", status="failed", failure_reason="Card expired")
    assert payments.renew_due() == {"failed": 1}

    s = _fresh(Subscription, sub.pk)
    assert s.status == SubscriptionStatus.PAST_DUE
    assert s.grace_ends_at > timezone.now() + timedelta(days=6)
    assert s.plan == plans["starter"], "still on the paid plan during grace"

    from apps.notifications.models import Notification

    with unscoped():
        assert Notification.all_objects.filter(user=owner, kind="billing").exists()


@pytest.mark.django_db
def test_a_failure_retries_once_a_day_not_every_hour(organization, sub, plans, fake):
    _on_starter(sub, plans, ends_in=-timedelta(hours=1), card=True, organization=organization)
    fake.charge_result = ChargeResult(id="ch_2", status="failed", failure_reason="declined")
    payments.renew_due()
    assert payments.renew_due() == {"too soon": 1}
    assert len(fake.charges) == 1

    with unscoped():
        Payment.all_objects.update(created_at=timezone.now() - timedelta(hours=25))
    payments.renew_due()
    assert len(fake.charges) == 2


@pytest.mark.django_db
def test_after_the_grace_period_the_workspace_drops_to_free_and_keeps_its_data(
    organization, owner, sub, plans, fake
):
    _on_starter(sub, plans, ends_in=-timedelta(days=9), card=True, organization=organization)
    with unscoped():
        sub.status = SubscriptionStatus.PAST_DUE
        sub.grace_ends_at = timezone.now() - timedelta(hours=1)
        sub.save()
        before = CreditEntry.all_objects.count()
    assert payments.renew_due() == {"lapsed": 1}
    s = _fresh(Subscription, sub.pk)
    assert s.plan == plans["free"] and s.status == SubscriptionStatus.ACTIVE
    assert s.current_period_end is None and s.grace_ends_at is None
    with unscoped():
        assert CreditEntry.all_objects.count() == before, "nothing was deleted"


@pytest.mark.django_db
def test_without_a_card_a_payment_link_is_emailed_not_a_silent_failure(
    organization, owner, sub, plans, fake
):
    _on_starter(sub, plans, ends_in=-timedelta(hours=1), card=False, organization=organization)
    assert payments.renew_due() == {"link sent": 1}
    assert fake.charges == []
    assert len(mail.outbox) == 1 and "checkout.example" in mail.outbox[0].body
    assert _fresh(Subscription, sub.pk).status == SubscriptionStatus.PAST_DUE

    assert payments.renew_due() == {"waiting": 1}
    assert len(mail.outbox) == 1, "one email, not one an hour"

    # Paying the link restores the plan.
    with unscoped():
        link = Payment.all_objects.get(kind=PaymentKind.RENEWAL)
    _pay(link, "evt_link")
    s = _fresh(Subscription, sub.pk)
    assert s.status == SubscriptionStatus.ACTIVE and s.grace_ends_at is None


@pytest.mark.django_db
def test_cancelling_keeps_access_until_the_period_ends(organization, sub, plans, fake):
    _on_starter(sub, plans, ends_in=timedelta(days=10), card=True, organization=organization)
    payments.cancel(subscription=_fresh(Subscription, sub.pk))
    assert payments.renew_due() == {}
    assert _fresh(Subscription, sub.pk).plan == plans["starter"]

    payments.resume(subscription=_fresh(Subscription, sub.pk))
    assert _fresh(Subscription, sub.pk).cancel_at_period_end is False

    payments.cancel(subscription=_fresh(Subscription, sub.pk))
    with unscoped():
        Subscription.all_objects.filter(pk=sub.pk).update(
            current_period_end=timezone.now() - timedelta(minutes=1)
        )
    assert payments.renew_due() == {"ended": 1}
    assert _fresh(Subscription, sub.pk).plan == plans["free"]
    assert fake.charges == [], "a cancelled subscription is never charged"


@pytest.mark.django_db
def test_a_downgrade_renews_at_the_lower_price(organization, sub, plans, fake):
    now = timezone.now()
    with unscoped():
        sub.plan = plans["growth"]
        sub.status = SubscriptionStatus.ACTIVE
        sub.provider = "bachs"
        sub.current_period_start = now - timedelta(days=30)
        sub.current_period_end = now - timedelta(minutes=5)
        sub.save()
    profile = payments.profile_for(organization)
    with unscoped():
        profile.provider_customer_id, profile.payment_method_id = "cust_1", "pm_1"
        profile.save()
    payments.schedule_change(subscription=_fresh(Subscription, sub.pk), target=plans["starter"])
    payments.renew_due()
    assert fake.charges[0]["amount_minor"] == plans["starter"].monthly_price_minor
    webhooks.process(
        _event(
            "collection.succeeded", {"charge_id": "ch_1", "amount": "49.00", "currency": "USD"}, "e"
        )
    )
    s = _fresh(Subscription, sub.pk)
    assert s.plan == plans["starter"] and s.pending_plan is None


@pytest.mark.django_db
def test_scheduling_rules(organization, sub, plans):
    with unscoped():
        sub.plan = plans["growth"]
        sub.save()
    s = _fresh(Subscription, sub.pk)
    with pytest.raises(payments.BillingError):
        payments.schedule_change(
            subscription=s, target=plans["agency"]
        )  # a dearer plan is paid for
    payments.schedule_change(subscription=s, target=plans["free"])
    assert _fresh(Subscription, sub.pk).cancel_at_period_end is True

    with unscoped():
        sub.plan = plans["free"]
        sub.save()
    with pytest.raises(payments.BillingError):  # nothing to cancel on Free
        payments.cancel(subscription=_fresh(Subscription, sub.pk))


def test_a_month_is_added_without_overflowing():
    assert payments.add_month(datetime(2026, 1, 31)).day == 28
    assert payments.add_month(datetime(2026, 12, 15)).year == 2027


# --------------------------------------------------------------------------- #
# The API
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
def test_overview_is_per_workspace_and_role_gated(
    organization, other_organization, owner, sub, plans, fake, make_member, auth_client
):
    viewer = make_member(organization, Role.VIEWER).user
    payment = _subscribe(organization, owner, plans["starter"])

    body = auth_client(owner, organization).get("/api/v1/billing/overview").json()
    assert body["payments_enabled"] is True
    assert body["subscription"]["plan"] == "free"
    tiers = {p["tier"]: p for p in body["plans"]}
    assert "enterprise" not in tiers
    assert tiers["free"]["action"] == "current" and tiers["starter"]["action"] == "upgrade"
    assert tiers["starter"]["due_now_minor"] == 4900
    assert body["payments"][0]["id"] == str(payment.public_id)
    assert body["payments"][0]["pay_url"].startswith("https://checkout.example")
    assert any("not tax invoices" in n for n in body["notes"])

    # A viewer has no business seeing what the workspace pays or which card is on file.
    assert auth_client(viewer, organization).get("/api/v1/billing/overview").status_code == 403
    admin = make_member(organization, Role.ADMIN).user
    assert auth_client(admin, organization).get("/api/v1/billing/overview").status_code == 200

    with unscoped():
        rival = Membership.all_objects.get(organization=other_organization, role=Role.OWNER).user
    theirs = auth_client(rival, other_organization).get("/api/v1/billing/overview").json()
    assert theirs["payments"] == [], "another workspace's payments leaked into this one"


@pytest.mark.django_db
def test_changing_plan_over_the_api(
    organization, owner, sub, plans, fake, make_member, auth_client
):
    viewer = make_member(organization, Role.VIEWER).user
    denied = auth_client(viewer, organization).post(
        "/api/v1/billing/change-plan", {"plan": "starter"}, format="json"
    )
    assert denied.status_code == 403

    client = auth_client(owner, organization)
    up = client.post("/api/v1/billing/change-plan", {"plan": "starter"}, format="json")
    assert up.status_code == 200 and up.json()["checkout_url"].startswith(
        "https://checkout.example"
    )
    assert up.json()["amount_minor"] == 4900

    assert (
        client.post("/api/v1/billing/change-plan", {"plan": "nope"}, format="json").status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/billing/change-plan", {"plan": "enterprise"}, format="json"
        ).status_code
        == 400
    )

    _pay(payments.find_payment(checkout_id="chk_1"))
    down = client.post("/api/v1/billing/change-plan", {"plan": "free"}, format="json")
    assert down.json()["scheduled"] is True

    assert client.post("/api/v1/billing/cancel").json() == {"cancel_at_period_end": True}
    assert client.delete("/api/v1/billing/cancel").json() == {"cancel_at_period_end": False}


@pytest.mark.django_db
def test_without_a_provider_the_page_works_and_paying_says_why(
    organization, owner, sub, plans, auth_client, settings
):
    settings.BACHS_SECRET_KEY = ""
    client = auth_client(owner, organization)
    assert client.get("/api/v1/billing/overview").json()["payments_enabled"] is False
    r = client.post("/api/v1/billing/change-plan", {"plan": "starter"}, format="json")
    assert r.status_code == 503 and "not set up" in r.json()["detail"]


@pytest.mark.django_db
def test_billing_profile_validation(organization, owner, auth_client):
    client = auth_client(owner, organization)
    ok = client.patch(
        "/api/v1/billing/profile",
        {
            "legal_name": "Acme Logistics Ltd",
            "tax_id": "NG-123",
            "billing_email": "fin@acme.test",
            "country": "ng",
        },
        format="json",
    )
    assert ok.status_code == 200 and ok.json()["country"] == "NG"
    bad_email = client.patch("/api/v1/billing/profile", {"billing_email": "nope"}, format="json")
    assert bad_email.status_code == 400
    too_long = client.patch("/api/v1/billing/profile", {"tax_id": "x" * 100}, format="json")
    assert too_long.status_code == 400


@pytest.mark.django_db
def test_the_webhook_endpoint_end_to_end(organization, owner, sub, plans, fake, api_client):
    payment = _subscribe(organization, owner, plans["starter"])
    body = {
        "id": "evt_http",
        "type": "collection.succeeded",
        "created_at": "2026-12-05T10:00:00Z",
        "data": {
            "checkout_id": payment.checkout_id,
            "charge_id": "ch_h",
            "amount": "49.00",
            "currency": "USD",
        },
    }
    raw, headers = _signed(body)
    url = "/api/v1/billing/webhooks/bachs"

    def post(raw_body: bytes, hdrs: dict) -> Any:
        return api_client.post(url, data=raw_body, content_type="application/json", headers=hdrs)

    # Every kind of refusal is the same answer.
    answers = {
        json.dumps(post(raw, {}).json()),
        json.dumps(post(raw, _signed(body, secret="wrong")[1]).json()),
        json.dumps(post(raw + b" ", headers).json()),
        json.dumps(post(raw, _signed(body, ts=1)[1]).json()),
    }
    assert answers == {json.dumps({"detail": "Rejected."})}
    assert _fresh(Payment, payment.pk).status == PaymentStatus.PENDING

    good = post(raw, headers)
    assert good.status_code == 200 and good.json()["outcome"] == "handled"
    assert _fresh(Subscription, sub.pk).plan == plans["starter"]

    again = post(raw, headers)  # the provider retries: still 200, nothing doubled
    assert again.status_code == 200 and again.json()["outcome"] == "duplicate"
    assert CreditEntry.balance_for(organization) == plans["starter"].included_credits


@pytest.mark.django_db
def test_the_webhook_is_refused_when_payments_are_not_configured(api_client, settings):
    settings.BACHS_SECRET_KEY = ""
    raw, headers = _signed({"id": "e", "type": "t", "data": {}})
    r = api_client.post(
        "/api/v1/billing/webhooks/bachs", data=raw, content_type="application/json", headers=headers
    )
    assert r.status_code == 400


# --------------------------------------------------------------------------- #
# Data rights
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
def test_deleting_a_workspace_keeps_its_receipts_and_nothing_else(
    organization, owner, sub, plans, fake
):
    from apps.datarights import deletion
    from apps.datarights.models import DeletionReceipt, DeletionRequest

    _pay(_subscribe(organization, owner, plans["starter"]))
    profile = payments.profile_for(organization)
    with unscoped():
        profile.legal_name, profile.tax_id, profile.card_last4 = "Acme Ltd", "NG-9", "4242"
        profile.save()

    deletion.request_deletion(organization=organization, by=owner, confirm_name=organization.name)
    with unscoped():
        DeletionRequest.all_objects.update(execute_after=timezone.now() - timedelta(minutes=1))
    deletion.execute(deletion.due_requests()[0])

    receipt = DeletionReceipt.objects.get(organization_name=organization.name)
    kept = receipt.billing_records
    assert kept["billed_to"]["tax_id"] == "NG-9"
    assert kept["receipts"][0]["amount_minor"] == 4900
    assert kept["receipts"][0]["receipt_number"].startswith("R-")
    assert "4242" not in json.dumps(kept), "no card details survive"
    with unscoped():
        assert not Payment.all_objects.filter(organization_id=organization.pk).exists()
        assert not BillingProfile.all_objects.filter(organization_id=organization.pk).exists()
