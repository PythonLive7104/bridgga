"""Finding people who need what the customer sells, now.

The model searches the web and proposes leads. It is not trusted: a lead is
shown only after its page has been fetched and checked here. A closed or old
post is dropped, so is a quote that is not on a page we could read, and a
drafted message that claims something the seller never said is removed.

Some sites refuse automated reading. Those leads are kept, marked
``unchecked``, so the person can open the link and judge for themselves.
"""

from __future__ import annotations

import html
import re
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlparse

import structlog
from django.conf import settings
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from apps.ai import language as ai_language
from apps.ai.providers.base import AIQuotaExhausted
from apps.ai.runner import run_prompt
from apps.billing.models import Subscription, SubscriptionStatus
from apps.billing.spend import SpendCapReached
from apps.campaigns.personalization import FALSE_FAMILIARITY, TELLS
from apps.common.tenancy import tenant_context
from apps.intelligence.fetcher import fetch_url
from apps.leads.models import NeedKind, NeedSearch, NeedSearchStatus
from apps.messaging.briefing import FALSE_CLAIMS, NUMERIC_CLAIM

logger = structlog.get_logger(__name__)

MIN_OFFER = 20
MAX_OFFER = 1000
MAX_AGE_DAYS = 60
#: Sites that answer a program with a shell or a wall, not the post.
UNREADABLE_HOSTS = ("reddit.com", "linkedin.com", "facebook.com", "x.com", "twitter.com")
#: Less text than this is a script shell or a block page, so a missing quote
#: proves nothing.
THIN_PAGE = 1500


class NeedSearchRefused(Exception):
    """The search was not started, and why. The message is shown to the customer."""


def _norm(text: str) -> str:
    return re.sub(r"[^\w]+", " ", html.unescape(text or "")).strip().lower()


def _date(value: str) -> date | None:
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError:
        return None


def check_quote(url: str, quote: str) -> str:
    """``confirmed``, ``unchecked`` (page unreadable) or ``absent``."""
    host = (urlparse(url).hostname or "").lower()
    if any(host == h or host.endswith(f".{h}") for h in UNREADABLE_HOSTS):
        return "unchecked"
    try:
        page = fetch_url(url, timeout=12)
    except Exception:
        return "unchecked"
    if page.status_code in (404, 410):
        return "absent"
    if page.status_code >= 400:
        return "unchecked"
    body = re.sub(r"<(script|style)\b.*?</\1>", " ", page.body, flags=re.S | re.I)
    text = _norm(re.sub(r"<[^>]+>", " ", body))
    wanted = _norm(quote)
    if len(wanted.split()) >= 4 and wanted in text:
        return "confirmed"
    return "unchecked" if len(text) < THIN_PAGE else "absent"


def safe_message(message: str, *, offer: str) -> str:
    """The draft, or nothing if it claims what the seller never said."""
    text = (message or "").strip()
    lowered = _norm(text)
    if any(_norm(found) not in _norm(offer) for found in NUMERIC_CLAIM.findall(text)):
        return ""
    if any(_norm(phrase) in lowered for phrase in (*FALSE_CLAIMS, *FALSE_FAMILIARITY, *TELLS)):
        return ""
    return text


def verify(leads: list[dict], *, offer: str, kind: str, seen: set[str]) -> tuple[list[dict], int]:
    """The leads that may be shown, and how many were dropped."""
    today = timezone.now().date()
    kept: list[dict] = []
    dropped = 0
    for lead in leads:
        url = (lead.get("url") or "").strip()
        posted, closing = _date(lead.get("date_posted", "")), _date(lead.get("closing_date", ""))
        if (
            urlparse(url).scheme not in ("http", "https")
            or url in seen
            or (closing and closing < today)
            or (posted and posted < today - timedelta(days=MAX_AGE_DAYS))
        ):
            dropped += 1
            continue
        found = check_quote(url, lead.get("quote", ""))
        if found == "absent":
            dropped += 1
            continue
        seen.add(url)
        message = ""
        if kind == NeedKind.CUSTOMERS:
            message = safe_message(lead.get("message", ""), offer=offer)
        kept.append({**lead, "url": url, "message": message, "checked": found == "confirmed"})
    return kept, dropped


def paying_tier(organization: Any) -> str:
    """The plan the workspace pays for, or empty if it pays for none.

    Each search spends our money, so free workspaces get none. Past due still
    counts: there is a grace period before a workspace is limited. Trialing
    does not, because nothing has been paid.
    """
    with tenant_context(organization=organization):
        subscription = (
            Subscription.objects.filter(
                organization=organization,
                status__in=[SubscriptionStatus.ACTIVE, SubscriptionStatus.PAST_DUE],
            )
            .select_related("plan")
            .first()
        )
    return subscription.plan.tier if subscription else ""


def status(organization: Any) -> dict[str, Any]:
    """What the screen needs before offering the button.

    A failed search does not use up the month: the customer got nothing. It
    does count towards the day, so a failing search cannot be repeated without
    end at our expense.
    """
    tier = paying_tier(organization)
    limit = settings.NEED_SEARCH_MONTHLY_LIMITS.get(tier, 0)
    daily = settings.NEED_SEARCH_DAILY_LIMITS.get(tier, 0)
    today = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
    with tenant_context(organization=organization):
        searches = NeedSearch.objects.filter(organization=organization)
        this_month = (
            searches.filter(created_at__gte=today.replace(day=1))
            .exclude(status=NeedSearchStatus.FAILED)
            .count()
        )
        this_day = searches.filter(created_at__gte=today).count()
    month_left = max(limit - this_month, 0)
    day_left = max(daily - this_day, 0)
    return {
        "paid": limit > 0,
        "monthly_limit": limit,
        "month_left": month_left,
        "searches_left": min(month_left, day_left),
    }


def create(*, organization: Any, kind: str, offer: str, place: str, user: Any) -> NeedSearch:
    text = (offer or "").strip()
    allowance = status(organization)
    if not allowance["paid"]:
        raise NeedSearchRefused(
            _("This search is part of the paid plans. Upgrade in Billing to use it.")
        )
    if kind not in NeedKind.values:
        raise NeedSearchRefused(_("Choose what you are looking for."))
    if not MIN_OFFER <= len(text) <= MAX_OFFER:
        raise NeedSearchRefused(
            _("Say what you sell and who it is for, in 20 to 1,000 characters.")
        )
    if not allowance["month_left"]:
        raise NeedSearchRefused(_("This month's searches are used up."))
    if not allowance["searches_left"]:
        raise NeedSearchRefused(_("Today's search limit has been reached. Try again tomorrow."))
    with tenant_context(organization=organization):
        return NeedSearch.objects.create(
            organization=organization,
            kind=kind,
            offer=text,
            place=(place or "").strip()[:120],
            requested_by=user if getattr(user, "pk", None) else None,
        )


def run(
    *, organization: Any, record: NeedSearch, language: str = "en", provider: Any = None
) -> None:
    """Search, check and store. Never raises: the outcome is on the record."""
    with translation.override(language), tenant_context(organization=organization):
        try:
            result = run_prompt(
                organization=organization,
                prompt="need_finder",
                user_content=(
                    f"KIND: {record.kind.upper()}\nTODAY: {timezone.now().date()}\n"
                    f"SINCE: {timezone.now().date() - timedelta(days=MAX_AGE_DAYS)}\n"
                    f"WHERE: {record.place or 'anywhere'}\nWHAT THE USER SELLS:\n{record.offer}"
                ),
                feature="need_finder",
                requested_by=record.requested_by,
                language_note=ai_language.reader_and_other_note(
                    other_fields="`quote` and `message`", other="the language of the post"
                ),
                provider=provider,
            )
            seen = {
                lead["url"]
                for earlier in NeedSearch.objects.filter(
                    organization=organization, kind=record.kind
                ).exclude(pk=record.pk)
                for lead in earlier.results
            }
            record.results, record.dropped = verify(
                [lead.model_dump() for lead in result.output.leads],
                offer=record.offer,
                kind=record.kind,
                seen=seen,
            )
            record.status = NeedSearchStatus.COMPLETED
        except Exception as exc:
            logger.warning("need_search_failed", error=str(exc)[:200])
            record.status = NeedSearchStatus.FAILED
            # The spending cap and an empty account are things the customer can
            # act on. Anything else is our fault and its text is for the log.
            if isinstance(exc, AIQuotaExhausted | SpendCapReached):
                record.error_message = str(exc)[:500]
            else:
                record.error_message = _("The search did not work. Please try again.")
        record.save()
