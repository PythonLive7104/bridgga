"""Which provider is in use. None, until a key is set."""

from __future__ import annotations

from django.conf import settings

from apps.billing.providers.base import BillingNotConfigured


def get_provider():
    key = getattr(settings, "BACHS_SECRET_KEY", "")
    if not key:
        raise BillingNotConfigured("Payments are not set up on this server yet.")
    from apps.billing.providers.bachs import BachsProvider

    return BachsProvider(
        secret_key=key, webhook_secret=getattr(settings, "BACHS_WEBHOOK_SECRET", "")
    )


def payments_enabled() -> bool:
    return bool(getattr(settings, "BACHS_SECRET_KEY", ""))
