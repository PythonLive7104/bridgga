"""A workspace's websites (PRD section 26, several per workspace).

A website here is a ``CompanyProfile``: the business behind it, its ICPs and
its market ranking all hang off one. Exactly one is *active*, and the rest of
the product reads the active one, so switching it switches everything at once
and no screen needs to know which website it is showing.

Removing one deletes that website's ICPs and market ranking with it. Prospects,
campaigns and conversations belong to the workspace and are left alone.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from django.db import transaction
from django.utils.translation import ngettext

from apps.billing.spend import website_limit
from apps.common.tenancy import tenant_context
from apps.intelligence.models import CompanyProfile, active_profile
from apps.intelligence.services import normalise_website_url


class WebsiteError(ValueError):
    """The request cannot be done; the message is written for the customer."""


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.").lower()


def list_websites(*, organization: Any) -> list[CompanyProfile]:
    with tenant_context(organization=organization):
        return list(
            CompanyProfile.objects.filter(organization=organization).order_by("created_at", "id")
        )


@transaction.atomic
def add_website(*, organization: Any, url: str) -> CompanyProfile:
    """Add a website and make it the one being worked on."""
    cleaned = normalise_website_url(url)
    if not cleaned or not _host(cleaned) or "." not in _host(cleaned):
        raise WebsiteError("Enter a website address, such as acme.com.")

    with tenant_context(organization=organization):
        existing = list(CompanyProfile.objects.filter(organization=organization))
        limit, plan_name = website_limit(organization=organization)
        if limit is not None and len(existing) >= limit:
            raise WebsiteError(
                ngettext(
                    "Your %(plan)s plan includes %(count)d website. Upgrade your plan to add more.",
                    "Your %(plan)s plan includes %(count)d websites. Upgrade your plan to "
                    "add more.",
                    limit,
                )
                % {"plan": plan_name, "count": limit}
            )
        if any(_host(profile.website) == _host(cleaned) for profile in existing):
            raise WebsiteError("That website is already in this workspace.")

        # A profile created blank by onboarding has no website yet. Use it
        # rather than leaving an empty one beside the new one.
        blank = next((p for p in existing if not p.website and not p.last_analyzed_at), None)
        CompanyProfile.objects.filter(organization=organization, is_active=True).update(
            is_active=False
        )
        if blank is not None:
            blank.website = cleaned[:2048]
            blank.is_active = True
            blank.save(update_fields=["website", "is_active", "updated_at"])
            return blank
        return CompanyProfile.objects.create(
            organization=organization, website=cleaned[:2048], is_active=True
        )


@transaction.atomic
def activate(*, profile: CompanyProfile) -> CompanyProfile:
    with tenant_context(organization=profile.organization):
        CompanyProfile.objects.filter(organization=profile.organization, is_active=True).exclude(
            pk=profile.pk
        ).update(is_active=False)
        if not profile.is_active:
            profile.is_active = True
            profile.save(update_fields=["is_active", "updated_at"])
    return profile


@transaction.atomic
def remove(*, profile: CompanyProfile) -> None:
    organization = profile.organization
    with tenant_context(organization=organization):
        others = CompanyProfile.objects.filter(organization=organization).exclude(pk=profile.pk)
        if not others.exists():
            raise WebsiteError("This is the only website. Add another before removing it.")
        was_active = profile.is_active
        profile.delete()
        if was_active:
            successor = active_profile(organization)
            if successor is not None:
                activate(profile=successor)
