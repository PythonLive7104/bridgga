"""Subscriptions: paying, renewing, failing, leaving (PRD sections 67 and 68).

## One rule runs through this file

**A payment confirmation is checked against what we asked for.** A
``Payment`` row exists, with its expected amount, before the customer is sent
anywhere. A webhook says "this checkout was paid": we look it up, compare the
amount and currency, and only then grant anything. A confirmation that matches
no row grants nothing and is recorded as unmatched; one for the wrong amount is
held for a person. Access never depends on a payload's own claims.

## Time

* **Upgrade** -- charged now, for the difference, prorated over what is left of
  the paid period. The period dates do not move; the next renewal charges the
  new plan's full price.
* **Downgrade** -- takes effect at the next renewal. Nothing is refunded:
  the customer has paid for the month they are in.
* **Cancel** -- access continues until the paid period ends.
* **Renewal** -- charged to the saved card. With no usable card, a payment link
  is emailed instead, which is slower but never fails silently.
* **Failure** -- seven days of grace, a retry a day, then the workspace moves to
  the Free plan. **Nothing is deleted:** data stays, limits drop.

## Not here

Seats billed per head, add-ons, usage billing, tax calculation and refunds from
inside the product are not built. See ADR 0028.
"""

from __future__ import annotations

import calendar
from datetime import datetime, timedelta
from typing import Any

import structlog
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from apps.billing.models import (
    BillingProfile,
    CreditEntry,
    CreditEntryReason,
    Payment,
    PaymentKind,
    PaymentStatus,
    Plan,
    PlanTier,
    Subscription,
    SubscriptionStatus,
    WebhookEvent,
)
from apps.billing.providers.bachs import minor_units
from apps.billing.providers.base import BillingNotConfigured, ProviderError
from apps.billing.providers.registry import get_provider
from apps.common.tenancy import unscoped

logger = structlog.get_logger(__name__)

GRACE = timedelta(days=7)
RETRY_AFTER = timedelta(hours=24)
#: A charge that has produced no answer this long after it was made is treated
#: as failed rather than left pending forever.
CHARGE_PATIENCE = timedelta(days=3)
#: Below this an upgrade is charged this much instead. Card networks refuse tiny
#: amounts, and the alternative -- granting the plan for nothing -- is worse.
MINIMUM_CHARGE_MINOR = 100


class BillingError(Exception):
    """A refusal a person can read."""


def add_month(moment: datetime) -> datetime:
    """The same day next month, clamped (31 January becomes 28 February)."""
    month = moment.month % 12 + 1
    year = moment.year + (1 if moment.month == 12 else 0)
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


# --------------------------------------------------------------------------- #
# Reading state
# --------------------------------------------------------------------------- #


def current_subscription(organization: Any) -> Subscription | None:
    with unscoped():
        return (
            Subscription.all_objects.select_related("plan", "pending_plan")
            .filter(organization=organization)
            .exclude(status=SubscriptionStatus.CANCELED)
            .first()
        )


def profile_for(organization: Any) -> BillingProfile:
    with unscoped():
        profile, _ = BillingProfile.all_objects.get_or_create(organization=organization)
    return profile


def free_plan() -> Plan:
    plan = Plan.objects.filter(tier=PlanTier.FREE).first()
    if plan is None:
        raise BillingError("The Free plan has not been set up on this server.")
    return plan


def proration(
    *, subscription: Subscription, target: Plan, now: datetime
) -> tuple[int, datetime | None]:
    """(amount to charge now, period end to keep) for moving up to ``target``.

    From the Free plan there is no paid period to prorate against: the full
    price, and a fresh period.
    """
    old = subscription.plan
    has_period = (
        old.monthly_price_minor > 0
        and subscription.current_period_end is not None
        and subscription.current_period_start is not None
        and subscription.current_period_end > now
    )
    if not has_period:
        return target.monthly_price_minor, None

    total = (subscription.current_period_end - subscription.current_period_start).total_seconds()
    left = (subscription.current_period_end - now).total_seconds()
    fraction = max(0.0, min(1.0, left / total)) if total > 0 else 0.0
    amount = round((target.monthly_price_minor - old.monthly_price_minor) * fraction)
    return max(amount, MINIMUM_CHARGE_MINOR), subscription.current_period_end


# --------------------------------------------------------------------------- #
# Choosing a plan
# --------------------------------------------------------------------------- #


def start_checkout(*, organization: Any, user: Any, target: Plan) -> Payment:
    """Make the payment row, then the provider's checkout, and hand back the link.

    Called for an upgrade, or for a first paid plan. Moving down is
    ``schedule_change``.
    """
    subscription = current_subscription(organization)
    if subscription is None:
        raise BillingError("This workspace has no subscription yet. Seed the plans first.")
    if not target.is_public or target.monthly_price_minor <= 0:
        raise BillingError("That plan cannot be bought online. Contact us for Enterprise.")
    if subscription.plan_id == target.pk and subscription.status == SubscriptionStatus.ACTIVE:
        raise BillingError("You are already on that plan.")
    if (
        target.monthly_price_minor <= subscription.plan.monthly_price_minor
        and subscription.plan.monthly_price_minor > 0
    ):
        raise BillingError("Moving to a cheaper plan is scheduled, not paid for.")

    provider = get_provider()  # raises BillingNotConfigured before any row is made
    now = timezone.now()
    amount, keep_end = proration(subscription=subscription, target=target, now=now)

    with unscoped():
        # The same person clicking twice must get the same link, not two
        # charges' worth of pending rows.
        existing = (
            Payment.all_objects.filter(
                organization=organization,
                kind=PaymentKind.SUBSCRIBE,
                status=PaymentStatus.PENDING,
                plan=target,
                amount_minor=amount,
                created_at__gte=now - timedelta(hours=1),
            )
            .exclude(checkout_url="")
            .first()
        )
        if existing is not None:
            return existing

        description = (
            f"{target.name} plan, prorated for the rest of this period"
            if keep_end
            else f"{target.name} plan, one month"
        )
        payment = Payment.all_objects.create(
            organization=organization,
            kind=PaymentKind.SUBSCRIBE,
            plan=target,
            amount_minor=amount,
            currency=target.currency,
            description=description,
            period_start=now,
            period_end=keep_end,
            requested_by=user,
        )

    profile = profile_for(organization)
    try:
        checkout = provider.create_checkout(
            amount_minor=amount,
            currency=target.currency,
            description=description,
            reference=str(payment.public_id),
            customer_email=profile.billing_email or user.email,
            customer_name=profile.legal_name or organization.name,
            success_url=f"{settings.FRONTEND_URL.rstrip('/')}/billing?payment=done",
            cancel_url=f"{settings.FRONTEND_URL.rstrip('/')}/billing?payment=cancelled",
            metadata={"payment_id": str(payment.public_id), "plan": target.tier},
            save_card=True,
            idempotency_key=str(payment.public_id),
        )
    except ProviderError as exc:
        with unscoped():
            Payment.all_objects.filter(pk=payment.pk).update(
                status=PaymentStatus.FAILED, failure_reason=str(exc)[:255]
            )
        raise BillingError(str(exc)) from exc

    with unscoped():
        payment.checkout_id = checkout.id
        payment.checkout_url = checkout.url
        payment.save(update_fields=["checkout_id", "checkout_url", "updated_at"])
    return payment


def schedule_change(*, subscription: Subscription, target: Plan) -> Subscription:
    """A move to a cheaper plan, taking effect when the paid period ends."""
    if target.pk == subscription.plan_id:
        raise BillingError("You are already on that plan.")
    if target.monthly_price_minor >= subscription.plan.monthly_price_minor:
        raise BillingError("Moving to a dearer plan is paid for now, not scheduled.")
    with unscoped():
        if target.tier == PlanTier.FREE:
            subscription.cancel_at_period_end = True
            subscription.pending_plan = None
        else:
            subscription.cancel_at_period_end = False
            subscription.pending_plan = target
        subscription.save(update_fields=["cancel_at_period_end", "pending_plan", "updated_at"])
    return subscription


def cancel(*, subscription: Subscription) -> Subscription:
    if subscription.plan.monthly_price_minor <= 0:
        raise BillingError("The Free plan has nothing to cancel.")
    with unscoped():
        subscription.cancel_at_period_end = True
        subscription.pending_plan = None
        subscription.save(update_fields=["cancel_at_period_end", "pending_plan", "updated_at"])
    return subscription


def resume(*, subscription: Subscription) -> Subscription:
    with unscoped():
        subscription.cancel_at_period_end = False
        subscription.pending_plan = None
        subscription.save(update_fields=["cancel_at_period_end", "pending_plan", "updated_at"])
    return subscription


# --------------------------------------------------------------------------- #
# Money arriving
# --------------------------------------------------------------------------- #


def find_payment(*, checkout_id: str = "", charge_id: str = "") -> Payment | None:
    with unscoped():
        qs = Payment.all_objects.select_related("organization", "plan")
        if checkout_id:
            found = qs.filter(checkout_id=checkout_id).first()
            if found:
                return found
        if charge_id:
            return qs.filter(charge_id=charge_id).first()
    return None


def handle_success(
    payment: Payment, *, charge_id: str, amount: str | int | float, currency: str
) -> str:
    """Grant what was paid for, once. Returns what happened."""
    with unscoped(), transaction.atomic():
        payment = (
            Payment.all_objects.select_for_update()
            .select_related("organization", "plan")
            .get(pk=payment.pk)
        )
        if payment.status in {PaymentStatus.SUCCEEDED, PaymentStatus.REFUNDED}:
            return "duplicate"

        if minor_units(amount) != payment.amount_minor or currency.upper() != payment.currency:
            payment.status = PaymentStatus.MISMATCH
            payment.charge_id = charge_id or payment.charge_id
            payment.failure_reason = (
                f"Expected {payment.amount_minor} {payment.currency}; received {amount} {currency}."
            )[:255]
            payment.save(update_fields=["status", "charge_id", "failure_reason", "updated_at"])
            _notify_billing(
                payment.organization,
                "A payment needs review",
                "A payment arrived that does not match the request. Nothing was changed.",
            )
            return "mismatch"

        now = timezone.now()
        subscription = current_subscription(payment.organization)
        if subscription is None:
            payment.status = PaymentStatus.MISMATCH
            payment.failure_reason = "Paid, but the workspace has no subscription."
            payment.save(update_fields=["status", "failure_reason", "updated_at"])
            return "mismatch"

        previous_plan = subscription.plan
        if payment.kind == PaymentKind.RENEWAL:
            start = subscription.current_period_end or now
            # A long-lapsed renewal starts today; a prompt one continues
            # seamlessly so the dates do not drift by however late we charged.
            if start < now - timedelta(days=31):
                start = now
            period_start, period_end = start, add_month(start)
            grant_credits = payment.plan.included_credits
        elif payment.period_end:
            # A prorated upgrade: same period, more plan.
            period_start, period_end = subscription.current_period_start or now, payment.period_end
            grant_credits = max(payment.plan.included_credits - previous_plan.included_credits, 0)
        else:
            period_start, period_end = now, add_month(now)
            grant_credits = payment.plan.included_credits

        subscription.plan = payment.plan
        subscription.status = SubscriptionStatus.ACTIVE
        subscription.provider = payment.provider
        subscription.currency = payment.currency
        subscription.current_period_start = period_start
        subscription.current_period_end = period_end
        subscription.cancel_at_period_end = False
        subscription.pending_plan = None
        subscription.grace_ends_at = None
        subscription.save()

        if (
            grant_credits > 0
            and not CreditEntry.all_objects.filter(
                organization=payment.organization,
                reason=CreditEntryReason.PLAN_ALLOWANCE,
                reference=str(payment.public_id),
            ).exists()
        ):
            CreditEntry.all_objects.create(
                organization=payment.organization,
                amount=grant_credits,
                reason=CreditEntryReason.PLAN_ALLOWANCE,
                description=f"{payment.plan.name} plan allowance",
                reference=str(payment.public_id),
            )

        payment.status = PaymentStatus.SUCCEEDED
        payment.charge_id = charge_id or payment.charge_id
        payment.paid_at = now
        payment.failure_reason = ""
        payment.receipt_number = f"R-{now:%Y}-{payment.pk:07d}"
        payment.save()

    _learn_customer(payment)
    logger.info("payment_succeeded", kind=payment.kind, plan=payment.plan.tier)
    return "succeeded"


def handle_failure(payment: Payment, reason: str) -> str:
    """A charge to a saved card did not go through."""
    with unscoped(), transaction.atomic():
        payment = (
            Payment.all_objects.select_for_update()
            .select_related("organization")
            .get(pk=payment.pk)
        )
        if payment.status != PaymentStatus.PENDING:
            return "ignored"
        payment.status = PaymentStatus.FAILED
        payment.failure_reason = (reason or "The card was declined.")[:255]
        payment.save(update_fields=["status", "failure_reason", "updated_at"])

        subscription = current_subscription(payment.organization)
        if subscription is not None and payment.kind == PaymentKind.RENEWAL:
            subscription.status = SubscriptionStatus.PAST_DUE
            if subscription.grace_ends_at is None:
                subscription.grace_ends_at = timezone.now() + GRACE
            subscription.save(update_fields=["status", "grace_ends_at", "updated_at"])

    grace = subscription.grace_ends_at if subscription else None
    _notify_billing(
        payment.organization,
        "Your payment failed",
        (payment.failure_reason or "The card was declined.")
        + (f" Update your payment method before {grace:%d %B}." if grace else ""),
    )
    return "failed"


def mark_expired(payment: Payment) -> None:
    with unscoped():
        Payment.all_objects.filter(pk=payment.pk, status=PaymentStatus.PENDING).update(
            status=PaymentStatus.EXPIRED
        )


# --------------------------------------------------------------------------- #
# The card on file
# --------------------------------------------------------------------------- #


def customer_id_from(data: dict[str, Any]) -> str:
    """A customer id from whichever shape the provider used, or ''."""
    for key in ("customer_id", "customer"):
        value = data.get(key)
        if isinstance(value, dict):
            value = value.get("id") or value.get("customer_id")
        if isinstance(value, str) and value:
            return value
    return ""


def attach_card(*, profile: BillingProfile, summary: dict[str, Any]) -> None:
    with unscoped():
        profile.payment_method_id = str(
            summary.get("payment_method_id") or profile.payment_method_id
        )
        profile.card_brand = str(summary.get("card_brand") or "")[:32]
        profile.card_last4 = str(summary.get("card_last4") or "")[:4]
        for field, key in (
            ("card_exp_month", "card_exp_month"),
            ("card_exp_year", "card_exp_year"),
        ):
            try:
                setattr(profile, field, int(summary[key]))
            except (KeyError, TypeError, ValueError):
                setattr(profile, field, None)
        profile.save()


def _learn_customer(payment: Payment) -> None:
    """After a first payment, find out who the provider calls this customer.

    The checkout object's shape was not readable when this was written, so this
    tries both plausible keys and does nothing if neither is there. The cost of
    that is a missing saved card, which ``renew_due`` answers by emailing a
    payment link: slower, never broken.
    """
    try:
        if not payment.checkout_id or payment.kind != PaymentKind.SUBSCRIBE:
            return
        session = get_provider().get_checkout(payment.checkout_id)
        customer = customer_id_from(session)
        if not customer:
            logger.info("customer_id_not_found_on_checkout")
            return
        profile = profile_for(payment.organization)
        with unscoped():
            profile.provider_customer_id = customer
            profile.save(update_fields=["provider_customer_id", "updated_at"])
        # The card-saved event may have arrived before we knew whose it was.
        with unscoped():
            for event in WebhookEvent.objects.filter(
                provider="bachs", event_type="payment_method.saved"
            ).order_by("-created_at")[:50]:
                if customer_id_from(event.summary) == customer:
                    attach_card(profile=profile, summary=event.summary)
                    break
    except (BillingNotConfigured, ProviderError) as exc:
        logger.info("customer_lookup_skipped", error=type(exc).__name__)
    except Exception as exc:
        logger.warning("customer_lookup_failed", error=type(exc).__name__)


# --------------------------------------------------------------------------- #
# Renewal
# --------------------------------------------------------------------------- #


def downgrade_to_free(subscription: Subscription, *, why: str) -> None:
    plan = free_plan()
    with unscoped():
        subscription.plan = plan
        subscription.status = SubscriptionStatus.ACTIVE
        subscription.current_period_start = None
        subscription.current_period_end = None
        subscription.cancel_at_period_end = False
        subscription.pending_plan = None
        subscription.grace_ends_at = None
        subscription.save()
    _notify_billing(
        subscription.organization,
        "Your workspace is on the Free plan",
        why + " Your data is untouched; plan limits now apply.",
    )


def _charge(payment: Payment, profile: BillingProfile) -> str:
    try:
        result = get_provider().charge_saved_card(
            customer_id=profile.provider_customer_id,
            payment_method_id=profile.payment_method_id,
            amount_minor=payment.amount_minor,
            currency=payment.currency,
            description=payment.description,
            reference=str(payment.public_id),
            # The same key on a retry: a lost answer must not become a second charge.
            idempotency_key=str(payment.public_id),
        )
    except ProviderError as exc:
        logger.info("renewal_charge_not_made", error=str(exc)[:80])
        return "retry"
    with unscoped():
        payment.charge_id = result.id
        payment.save(update_fields=["charge_id", "updated_at"])
    if result.status == "failed":
        handle_failure(payment, result.failure_reason or "The card was declined.")
        return "failed"
    if result.status in {"succeeded", "successful", "paid", "completed"}:
        # The provider's direct answer to our own authenticated request, for
        # the amount we asked for: as good as the webhook that will follow it.
        handle_success(
            payment,
            charge_id=result.id,
            amount=f"{payment.amount_minor / 100:.2f}",
            currency=payment.currency,
        )
        return "paid"
    return "processing"


def _send_pay_link(subscription: Subscription, payment: Payment, profile: BillingProfile) -> None:
    to = profile.billing_email
    if not to:
        owner = _first_owner_email(subscription.organization)
        to = owner
    if not to:
        return
    try:
        send_mail(
            f"Renew your {payment.plan.name} plan",
            f"Your {payment.plan.name} plan is due for renewal "
            f"({payment.amount_minor / 100:.2f} {payment.currency}).\n\n"
            f"Pay here: {payment.checkout_url}\n\n"
            "If it is not paid your workspace moves to the Free plan after a short grace "
            "period. "
            "Your data is not deleted.",
            None,
            [to],
        )
    except Exception as exc:
        logger.warning("pay_link_email_failed", error=type(exc).__name__)


def _first_owner_email(organization: Any) -> str:
    from apps.organizations.models import Membership
    from apps.organizations.roles import Role

    with unscoped():
        m = (
            Membership.all_objects.filter(
                organization=organization, role=Role.OWNER, is_active=True
            )
            .select_related("user")
            .first()
        )
    return m.user.email if m else ""


def _renew_one(subscription: Subscription, now: datetime) -> str:
    organization = subscription.organization

    if subscription.cancel_at_period_end:
        downgrade_to_free(subscription, why="Your subscription ended as requested.")
        return "ended"

    target = subscription.pending_plan or subscription.plan
    if target.monthly_price_minor <= 0:
        downgrade_to_free(subscription, why="Your plan changed as scheduled.")
        return "ended"

    with unscoped():
        live = (
            Payment.all_objects.filter(
                organization=organization, kind=PaymentKind.RENEWAL, status=PaymentStatus.PENDING
            )
            .order_by("-created_at")
            .first()
        )

    profile = profile_for(organization)

    if live is not None:
        if live.charge_id and live.created_at < now - CHARGE_PATIENCE:
            handle_failure(live, "The provider never confirmed the charge.")
            return "failed"
        if live.charge_id or live.checkout_url:
            return "waiting"
        return _charge(live, profile)  # a charge that was never made: try again, same key

    with unscoped():
        last = (
            Payment.all_objects.filter(organization=organization, kind=PaymentKind.RENEWAL)
            .order_by("-created_at")
            .first()
        )
    if last is not None and last.created_at > now - RETRY_AFTER:
        return "too soon"

    with unscoped():
        payment = Payment.all_objects.create(
            organization=organization,
            kind=PaymentKind.RENEWAL,
            plan=target,
            amount_minor=target.monthly_price_minor,
            currency=target.currency,
            description=f"{target.name} plan, one month",
        )

    if profile.can_charge_card:
        return _charge(payment, profile)

    try:
        checkout = get_provider().create_checkout(
            amount_minor=payment.amount_minor,
            currency=payment.currency,
            description=payment.description,
            reference=str(payment.public_id),
            customer_email=profile.billing_email or _first_owner_email(organization),
            customer_name=profile.legal_name or organization.name,
            success_url=f"{settings.FRONTEND_URL.rstrip('/')}/billing?payment=done",
            cancel_url=f"{settings.FRONTEND_URL.rstrip('/')}/billing",
            metadata={"payment_id": str(payment.public_id), "plan": target.tier},
            save_card=True,
            idempotency_key=str(payment.public_id),
        )
    except ProviderError:
        return "retry"
    with unscoped():
        payment.checkout_id, payment.checkout_url = checkout.id, checkout.url
        payment.save(update_fields=["checkout_id", "checkout_url", "updated_at"])
        subscription.status = SubscriptionStatus.PAST_DUE
        subscription.grace_ends_at = subscription.grace_ends_at or now + GRACE
        subscription.save(update_fields=["status", "grace_ends_at", "updated_at"])
    _send_pay_link(subscription, payment, profile)
    _notify_billing(
        organization,
        "Your renewal needs a payment",
        f"No card is saved, so we emailed a payment link. Pay before "
        f"{subscription.grace_ends_at:%d %B} "
        "to keep your plan.",
    )
    return "link sent"


def renew_due(now: datetime | None = None) -> dict[str, int]:
    """One pass over every subscription that owes, or is late. Safe to repeat.

    Run hourly. Idempotent by construction: a pending renewal is waited for, a
    recent attempt is not repeated, and a charge retry reuses its idempotency key.
    """
    now = now or timezone.now()
    outcomes: dict[str, int] = {}

    def count(word: str) -> None:
        outcomes[word] = outcomes.get(word, 0) + 1

    with unscoped():
        due = list(
            Subscription.all_objects.select_related("organization", "plan", "pending_plan")
            .filter(
                provider="bachs",
                status__in=[SubscriptionStatus.ACTIVE, SubscriptionStatus.PAST_DUE],
                current_period_end__isnull=False,
                current_period_end__lte=now,
            )
            .exclude(plan__tier=PlanTier.FREE)
        )

    for subscription in due:
        try:
            if (
                subscription.status == SubscriptionStatus.PAST_DUE
                and subscription.grace_ends_at
                and subscription.grace_ends_at <= now
            ):
                downgrade_to_free(
                    subscription, why="The last payment was not made within the grace period."
                )
                count("lapsed")
                continue
            count(_renew_one(subscription, now))
        except BillingNotConfigured:
            count("not configured")
        except Exception as exc:
            logger.error("renewal_failed", error=type(exc).__name__)
            count("error")
    return outcomes


def _notify_billing(organization: Any, title: str, body: str) -> None:
    from apps.notifications.models import Kind
    from apps.notifications.service import notify

    notify(
        organization=organization,
        kind=Kind.BILLING,
        title=title,
        body=body,
        link="/billing",
        dedupe_key=f"billing:{title}:{timezone.localdate()}",
    )
