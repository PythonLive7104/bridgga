"""Choosing the provider, from settings only.

Never from a request. Which data licence the platform uses is an operator
decision with a contract behind it, not something a customer selects.
"""

from __future__ import annotations

from django.conf import settings
from django.utils.module_loading import import_string

from apps.leads.discovery.base import ProspectProvider
from apps.leads.discovery.stub import SampleProvider


def get_provider() -> ProspectProvider | None:
    name = (getattr(settings, "PROSPECT_PROVIDER", "") or "").strip()
    if not name:
        return None
    if name == "sample":
        return SampleProvider()
    return import_string(name)()
