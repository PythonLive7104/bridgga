"""Bachs (https://docs.bachs.io), as read from its official documentation.

## What is documented, and what this code assumes

Documented and used as written: bearer authentication; sandbox and production
hosts; ``POST /v1/checkout-sessions`` with a ``pricing`` object and
``save_payment_method``; ``POST /v1/charges`` for a saved card with an
``Idempotency-Key``; ``GET /v1/checkout-sessions/{id}``; amounts as decimal
strings in **major** units; webhook signatures as HMAC-SHA256 over
``"{timestamp}.{raw_body}"``.

**Not read, so isolated here and treated defensively elsewhere:** the shape of
``collection.failed``, of the refund events, and of the checkout-session
object (where a customer id would be). Billing never depends on those alone:
see ``apps.billing.payments`` for what happens when they are absent.

**Unverified against the live service.** This was built from documentation and
tested against a stand-in. A first run in Bachs's sandbox is required before
real money moves, and ``docs/deploy.md`` says so.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from decimal import Decimal
from typing import Any

import httpx
import structlog

from apps.billing.providers.base import (
    BillingNotConfigured,
    ChargeResult,
    Checkout,
    ProviderError,
    VerifiedEvent,
)

logger = structlog.get_logger(__name__)

SANDBOX_URL = "https://sandbox-api.bachs.io"
LIVE_URL = "https://api.bachs.io"

#: The docs' own examples use five minutes. A replayed webhook older than this
#: is refused, so a captured request cannot be sent again next week.
TOLERANCE_SECONDS = 300

#: Only these are looked at when a payment is matched. Everything else in a
#: webhook body is ignored, and none of it is stored.
SUMMARY_KEYS = (
    "charge_id",
    "checkout_id",
    "status",
    "amount",
    "currency",
    "payment_method_id",
    "customer",
    "customer_id",
    "card_brand",
    "card_last4",
    "card_exp_month",
    "card_exp_year",
    "payment_id",
    "reason",
    "failure_reason",
)


def major_units(amount_minor: int, currency: str = "USD") -> str:
    """``4900`` USD becomes ``"49.00"``: Bachs takes decimal strings, never minor units."""
    return f"{(Decimal(amount_minor) / 100):.2f}"


def minor_units(amount: str | int | float | Decimal) -> int:
    return int((Decimal(str(amount)) * 100).to_integral_value())


class BachsProvider:
    name = "bachs"

    def __init__(
        self, *, secret_key: str, webhook_secret: str = "", client: httpx.Client | None = None
    ):
        if not secret_key:
            raise BillingNotConfigured("BACHS_SECRET_KEY is not set.")
        self.secret_key = secret_key
        self.webhook_secret = webhook_secret
        # The key says which world it belongs to; there is no separate switch to
        # get wrong. A sandbox key against production is a 401 anyway.
        self.base_url = SANDBOX_URL if secret_key.startswith("sk_sandbox_") else LIVE_URL
        self.sandbox = self.base_url == SANDBOX_URL
        self._client = client

    # -- HTTP ------------------------------------------------------------- #

    def _request(
        self, method: str, path: str, *, json: dict | None = None, idempotency_key: str = ""
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.secret_key}"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        client = self._client or httpx.Client(timeout=20.0)
        try:
            response = client.request(method, self.base_url + path, json=json, headers=headers)
        except httpx.HTTPError as exc:
            # Never include the request: it carries the key.
            logger.warning("bachs_unreachable", error=type(exc).__name__)
            raise ProviderError("The payment provider could not be reached. Try again.") from exc
        finally:
            if self._client is None:
                client.close()

        if response.status_code >= 400:
            logger.warning("bachs_error", status=response.status_code, path=path)
            if response.status_code in {401, 403}:
                raise ProviderError("The payment provider rejected our credentials.")
            raise ProviderError(
                f"The payment provider refused the request ({response.status_code})."
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise ProviderError("The payment provider sent an unreadable answer.") from exc
        return body if isinstance(body, dict) else {}

    # -- Operations ------------------------------------------------------- #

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
    ) -> Checkout:
        body = {
            "pricing": {"currency": currency, "amount": major_units(amount_minor, currency)},
            "customer": {"email": customer_email, "name": customer_name},
            "success_url": success_url,
            "cancel_url": cancel_url,
            "reference": reference[:128],
            "metadata": metadata,
            "save_payment_method": save_card,
            "payment_method_types": ["USD_CARD"],
            "expires_in_minutes": 1440,
        }
        data = self._request(
            "POST", "/v1/checkout-sessions", json=body, idempotency_key=idempotency_key
        )
        checkout_id, url = data.get("checkout_id"), data.get("checkout_url")
        if not checkout_id or not url:
            raise ProviderError("The payment provider did not return a checkout link.")
        return Checkout(
            id=str(checkout_id), url=str(url), expires_at=str(data.get("expires_at", ""))
        )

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
    ) -> ChargeResult:
        body = {
            "customer": customer_id,
            "payment_method": payment_method_id,
            "amount": major_units(amount_minor, currency),
            "currency": currency,
            "description": description[:200],
            "reference": reference[:128],
        }
        data = self._request("POST", "/v1/charges", json=body, idempotency_key=idempotency_key)
        charge_id = data.get("payment_id") or data.get("id")
        if not charge_id:
            raise ProviderError("The payment provider did not return a charge id.")
        # A declined card is a 201 with status "failed", not an HTTP error.
        return ChargeResult(
            id=str(charge_id),
            status=str(data.get("status", "")).lower(),
            failure_reason=str(data.get("failure_reason") or data.get("narration") or ""),
        )

    def get_checkout(self, checkout_id: str) -> dict[str, Any]:
        return self._request("GET", f"/v1/checkout-sessions/{checkout_id}")

    # -- Webhooks --------------------------------------------------------- #

    def verify_webhook(self, *, body: bytes, headers: dict[str, str]) -> VerifiedEvent:
        """Check the signature on the **raw** body, then parse it.

        Raises ``ValueError`` for anything wrong. The caller gives every
        refusal the same answer, so this is not an oracle.
        """
        import json

        if not self.webhook_secret:
            raise ValueError("no webhook secret configured")

        lowered = {k.lower(): v for k, v in headers.items()}
        v2 = lowered.get("x-bachs-signature-v2", "")
        timestamp = ""
        candidates: list[str] = []
        if v2:
            for part in v2.split(","):
                key, _, value = part.strip().partition("=")
                if key == "t":
                    timestamp = value
                elif key == "v1":
                    # Several v1 values appear while a secret is being rotated.
                    candidates.append(value)
        else:
            timestamp = lowered.get("x-bachs-timestamp", "")
            if lowered.get("x-bachs-signature"):
                candidates.append(lowered["x-bachs-signature"])

        if not timestamp or not candidates:
            raise ValueError("missing signature")
        try:
            age = abs(time.time() - int(timestamp))
        except ValueError as exc:
            raise ValueError("bad timestamp") from exc
        if age > TOLERANCE_SECONDS:
            raise ValueError("timestamp outside tolerance")

        signed = timestamp.encode() + b"." + body
        expected = hmac.new(self.webhook_secret.encode(), signed, hashlib.sha256).hexdigest()
        if not any(hmac.compare_digest(expected, c) for c in candidates):
            raise ValueError("signature mismatch")

        try:
            payload = json.loads(body)
        except ValueError as exc:
            raise ValueError("unreadable body") from exc
        if not isinstance(payload, dict) or not payload.get("id") or not payload.get("type"):
            raise ValueError("not an event")

        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        return VerifiedEvent(
            id=str(payload["id"]),
            type=str(payload["type"]),
            occurred_at=str(payload.get("created_at", "")),
            data={k: data[k] for k in SUMMARY_KEYS if k in data},
        )
