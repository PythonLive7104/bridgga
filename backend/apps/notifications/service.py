"""Raise a notification (PRD section 73).

``notify`` is called from the code that knows something happened -- the reply
classifier, the booking service, the campaign pause. Those are doing something
more important than notifying, so the contract is: **never raise**. A failure
here is logged and swallowed; a reply that is classified but not announced is
a small loss, and a classifier that crashes because a mail server is down is
a large one.
"""

from __future__ import annotations

from typing import Any

import structlog
from django.db import transaction

from apps.common.tenancy import unscoped
from apps.notifications.models import DEFAULT_EMAIL, Kind, Notification, NotificationPreference
from apps.organizations.roles import Capability, role_has_capability

logger = structlog.get_logger(__name__)

#: Who may be told. A viewer has no business being emailed about a failing
#: mailbox, and a sales rep cannot fix one.
REQUIRED_CAPABILITY: dict[str, str] = {
    Kind.HOT_LEAD: Capability.CONVERSATION_VIEW,
    Kind.REPLY: Capability.CONVERSATION_VIEW,
    Kind.MEETING: Capability.PIPELINE_VIEW,
    Kind.OPPORTUNITY: Capability.PIPELINE_VIEW,
    Kind.CAMPAIGN_PAUSED: Capability.CAMPAIGN_VIEW,
    Kind.INTEGRATION_ERROR: Capability.INTEGRATION_MANAGE,
    Kind.BILLING: Capability.BILLING_MANAGE,
}


def channels_for(*, organization: Any, user: Any, kind: str) -> tuple[bool, bool]:
    """(in_app, email) for one person and kind, falling back to the defaults."""
    with unscoped():
        pref = NotificationPreference.all_objects.filter(
            organization=organization, user=user, kind=kind
        ).first()
    if pref is None:
        return True, DEFAULT_EMAIL.get(kind, False)
    return pref.in_app, pref.email


def recipients_for(*, organization: Any, kind: str) -> list[Any]:
    from apps.organizations.models import Membership

    needed = REQUIRED_CAPABILITY[kind]
    with unscoped():
        members = Membership.all_objects.filter(organization=organization, is_active=True)
        return [
            m.user for m in members.select_related("user") if role_has_capability(m.role, needed)
        ]


def notify(
    *,
    organization: Any,
    kind: str,
    title: str = "",
    body: str = "",
    link: str = "",
    dedupe_key: str = "",
    code: str = "",
    params: dict[str, Any] | None = None,
) -> int:
    """Tell everyone entitled and interested. Returns how many were notified.

    Pass ``code`` and ``params`` (see ``messages.py``) and the wording is built
    at read time in the reader's language; ``title`` and ``body`` are then the
    English fallback, filled in here if left empty.
    """
    try:
        if code and not title:
            from apps.notifications.messages import render

            built = render(code, params, language="en")
            if built:
                title, body = built[0], body or built[1]
        return _notify(
            organization=organization,
            kind=kind,
            title=title,
            body=body,
            link=link,
            dedupe_key=dedupe_key,
            code=code,
            params=params or {},
        )
    except Exception as exc:
        logger.warning("notify_failed", kind=str(kind), error=type(exc).__name__)
        return 0


def _notify(*, organization, kind, title, body, link, dedupe_key, code, params) -> int:
    if kind not in Kind.values:
        raise ValueError(f"unknown notification kind {kind!r}")
    if link and not link.startswith("/"):
        raise ValueError("a notification link is an in-app path")

    made = 0
    for user in recipients_for(organization=organization, kind=kind):
        in_app, email = channels_for(organization=organization, user=user, kind=kind)
        if not in_app and not email:
            continue
        key = f"{dedupe_key}" if dedupe_key else ""
        with unscoped():
            if key and Notification.all_objects.filter(user=user, dedupe_key=key).exists():
                continue
            row = Notification.all_objects.create(
                organization=organization,
                user=user,
                kind=kind,
                title=title[:200],
                body=body,
                link=link,
                code=code,
                params=params,
                dedupe_key=key,
                in_app=in_app,
            )
        made += 1
        if email:
            from apps.notifications.tasks import send_notification_email

            transaction.on_commit(lambda pk=row.pk: send_notification_email.delay(pk))
    return made
