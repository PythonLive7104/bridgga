"""What billing needs from a payment provider.

The billing code talks to this, never to a provider's own vocabulary, so a
second provider (Paystack, Stripe) is one more class and not a rewrite.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


class BillingNotConfigured(Exception):
    """No payment provider is set up. The product works; paying does not."""


class ProviderError(Exception):
    """The provider refused or could not be reached. Safe to show a person."""


@dataclass(frozen=True)
class Checkout:
    id: str
    url: str
    expires_at: str = ""


@dataclass(frozen=True)
class ChargeResult:
    id: str
    #: ``processing``, ``failed`` or a provider's own success word. A declined
    #: card is an ordinary answer, not an exception.
    status: str
    failure_reason: str = ""


@dataclass(frozen=True)
class VerifiedEvent:
    id: str
    type: str
    occurred_at: str
    data: dict[str, Any] = field(default_factory=dict)


class PaymentProvider(Protocol):
    name: str

    def create_checkout(
        self,
        *,
        amount_minor: int,
        currency: str,
        description: str,
        reference: str,
        customer_email: str,
        customer_name: str,
        success_url: str,
        cancel_url: str,
        metadata: dict[str, str],
        save_card: bool,
        idempotency_key: str,
    ) -> Checkout: ...

    def charge_saved_card(
        self,
        *,
        customer_id: str,
        payment_method_id: str,
        amount_minor: int,
        currency: str,
        description: str,
        reference: str,
        idempotency_key: str,
    ) -> ChargeResult: ...

    def get_checkout(self, checkout_id: str) -> dict[str, Any]: ...

    def verify_webhook(self, *, body: bytes, headers: dict[str, str]) -> VerifiedEvent: ...
