"""Provider events: verified, recorded once, then acted on (PRD section 67).

Every refusal looks the same from outside (``views.BillingWebhookView``), and a
duplicate is answered 200: the provider retries anything else, forever.

## What each event does

* ``collection.succeeded`` -- the only event that grants anything. Matched to a
  ``Payment`` by checkout or charge id and checked against its expected amount.
* ``collection.failed`` -- fails a **charge to a saved card**. For a checkout it
  does nothing: the provider keeps a failed checkout open so the customer can try
  another card, and failing it here would block them.
* ``collection.underpaid`` -- held for a person.
* ``checkout.expired`` -- a pending checkout is closed.
* ``payment_method.saved`` -- the card on file, if we know whose customer it is.
* refunds and disputes -- recorded and flagged. Their payloads were not readable
  when this was written, so nothing changes automatically: a person decides
  whether access should.
* everything else is stored as ``ignored``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import structlog
from django.db import IntegrityError, transaction
from django.utils.dateparse import parse_datetime

from apps.billing import payments
from apps.billing.models import BillingProfile, Payment, PaymentStatus, WebhookEvent
from apps.billing.providers.base import VerifiedEvent
from apps.common.tenancy import unscoped

logger = structlog.get_logger(__name__)

REVIEW_TYPES = {
    "refund.created",
    "refund.paid",
    "refund.failed",
    "dispute.created",
    "dispute.updated",
}


def _when(value: str) -> datetime | None:
    return parse_datetime(value) if value else None


def process(event: VerifiedEvent) -> str:
    """Record and act. Returns ``duplicate`` for a redelivery, else the outcome."""
    try:
        with transaction.atomic():
            row = WebhookEvent.objects.create(
                provider="bachs",
                event_id=event.id,
                event_type=event.type,
                occurred_at=_when(event.occurred_at),
                summary=event.data,
            )
    except IntegrityError:
        return "duplicate"

    outcome, detail = _dispatch(event)
    WebhookEvent.objects.filter(pk=row.pk).update(outcome=outcome, detail=detail[:255])
    return outcome


def _dispatch(event: VerifiedEvent) -> tuple[str, str]:
    data: dict[str, Any] = event.data
    checkout_id = str(data.get("checkout_id") or "")
    charge_id = str(data.get("charge_id") or data.get("payment_id") or "")

    if event.type == "payment_method.saved":
        return _card_saved(data)

    if event.type in REVIEW_TYPES:
        payment = payments.find_payment(charge_id=charge_id) if charge_id else None
        if payment is not None:
            payments._notify_billing(
                payment.organization,
                "A refund or dispute was recorded",
                "Check your payment provider's dashboard. Access has not been changed.",
            )
        return "needs_review", "no automatic action; a person decides"

    if event.type not in {
        "collection.succeeded",
        "collection.failed",
        "collection.underpaid",
        "checkout.expired",
    }:
        return "ignored", ""

    payment = payments.find_payment(checkout_id=checkout_id, charge_id=charge_id)
    if payment is None:
        logger.warning("webhook_unmatched", type=event.type)
        return "unmatched", "no payment of ours has this checkout or charge id"

    if event.type == "collection.succeeded":
        result = payments.handle_success(
            payment,
            charge_id=charge_id,
            amount=data.get("amount", ""),
            currency=str(data.get("currency", "")),
        )
        return ("handled" if result in {"succeeded", "duplicate"} else "needs_review"), result

    if event.type == "collection.underpaid":
        with unscoped():
            Payment.all_objects.filter(pk=payment.pk, status=PaymentStatus.PENDING).update(
                status=PaymentStatus.MISMATCH,
                failure_reason="The provider reported an underpayment.",
            )
        payments._notify_billing(
            payment.organization,
            "A payment was short",
            "Nothing was changed. Check the provider dashboard.",
        )
        return "needs_review", "underpaid"

    if event.type == "collection.failed":
        if payment.charge_id and payment.charge_id == charge_id:
            return "handled", payments.handle_failure(
                payment, str(data.get("failure_reason") or data.get("reason") or "")
            )
        return "ignored", "a failed checkout stays open for another try"

    payments.mark_expired(payment)
    return "handled", "expired"


def _card_saved(data: dict[str, Any]) -> tuple[str, str]:
    customer = payments.customer_id_from(data)
    if not customer:
        return "unmatched", "no customer on the event"
    with unscoped():
        profile = BillingProfile.all_objects.filter(provider_customer_id=customer).first()
    if profile is None:
        # Normal: the card event can arrive before we know whose customer this
        # is. It is kept, and attached when the first payment reveals the customer.
        return "handled", "kept until the customer is known"
    payments.attach_card(profile=profile, summary=data)
    return "handled", "card attached"
