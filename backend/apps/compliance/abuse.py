"""Acting on an abuse finding (PRD section 64).

Section 64 lists six actions. This module applies three of them and
*recommends* the other three, and that split is the one decision everything
else here serves.

**A machine may slow a customer down. It may not end their business.**

Warn, throttle and pause are reversible: a false positive costs a delay that
somebody undoes in one click. Not acting on a 0.6% complaint rate costs a
sending domain -- and on a shared provider IP, somebody else's domain too. So
those happen without asking.

Identity verification, account review and suspension are not reversible in
the way that matters. A suspended customer has already told their team the
product broke, and unsuspending them does not undo that conversation. Those
are recorded as recommended, and a person decides.

## Every action says who took it

``EnforcementAction.applied_by`` is null for an automatic action and a user
for a human one. A customer asking "who stopped my campaign?" gets either a
name or "we did, automatically, and here is the measurement". Both are
answers; "it just stopped" is not.

## Pausing is at the level the problem is at

A complaint rate belongs to a mailbox, so a mailbox is paused and the
customer's other mailboxes keep working. Repeated opt-out violations belong
to the organization, because the stale list is theirs rather than one
mailbox's. Pausing more than the problem requires is its own kind of
false positive.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import structlog
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.compliance.abuse_detectors import Finding
from apps.compliance.abuse_models import (
    AUTOMATIC_ACTIONS,
    AbuseFinding,
    AbuseKind,
    Action,
    EnforcementAction,
    Severity,
)

logger = structlog.get_logger(__name__)

#: Which action a serious finding of each kind justifies automatically.
#: A finding with no entry here is recorded and warned about, nothing more --
#: so adding a detector cannot accidentally start pausing people.
AUTOMATIC_RESPONSE: dict[str, str] = {
    AbuseKind.COMPLAINT_RATE: Action.SENDING_PAUSED,
    AbuseKind.BOUNCE_RATE: Action.SENDING_PAUSED,
    AbuseKind.OPT_OUT_VIOLATION: Action.THROTTLED,
    AbuseKind.MALICIOUS_LINK: Action.CAMPAIGN_PAUSED,
    AbuseKind.PHISHING_CONTENT: Action.CAMPAIGN_PAUSED,
}

#: What a critical finding recommends a human do. Recorded, not applied.
HUMAN_RESPONSE: dict[str, str] = {
    AbuseKind.MALICIOUS_LINK: Action.REVIEW_REQUESTED,
    AbuseKind.PHISHING_CONTENT: Action.REVIEW_REQUESTED,
    AbuseKind.SUSPICIOUS_SIGNUP: Action.REVIEW_REQUESTED,
}


@dataclass
class EnforcementReport:
    opened: int = 0
    repeated: int = 0
    actions: list[str] = field(default_factory=list)
    recommended: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "opened": self.opened,
            "repeated": self.repeated,
            "actions": self.actions,
            "recommended": self.recommended,
        }


def record(*, organization: Any, finding: Finding) -> tuple[Any, bool]:
    """Store a finding, or touch the open one for the same condition.

    Returns ``(row, is_new)``. A detector running every five minutes must not
    create a new row each time, or the real signal drowns in its own
    repetitions -- so the uniqueness is on the condition and a repeat bumps
    ``times_seen`` instead.
    """
    now = timezone.now()
    try:
        with transaction.atomic():
            row = AbuseFinding.all_objects.create(
                organization=organization,
                kind=finding.kind,
                severity=finding.severity,
                detail=finding.detail[:500],
                fix=finding.fix[:400],
                evidence=finding.evidence,
                campaign=finding.campaign,
                mailbox=finding.mailbox,
                fingerprint=finding.fingerprint,
                first_seen_at=now,
                last_seen_at=now,
            )
        return row, True
    except IntegrityError:
        pass

    row = AbuseFinding.all_objects.get(
        organization=organization, kind=finding.kind, fingerprint=finding.fingerprint
    )
    AbuseFinding.all_objects.filter(pk=row.pk).update(
        last_seen_at=now,
        times_seen=row.times_seen + 1,
        # The numbers move while the condition persists, so the detail and
        # the severity are refreshed. The finding is the same problem.
        detail=finding.detail[:500],
        severity=finding.severity,
        evidence=finding.evidence,
        updated_at=now,
    )
    row.refresh_from_db()
    return row, False


def apply(
    *,
    organization: Any,
    finding_row: Any,
    action: str,
    reason: str,
    user: Any = None,
) -> Any:
    """Take one action and record who took it.

    Refuses to apply a human-only action without a user. That is the whole
    guarantee of this module expressed as a precondition rather than a
    convention -- a future caller cannot suspend somebody by forgetting to
    pass a name.
    """
    if user is None and action not in AUTOMATIC_ACTIONS:
        raise ValueError(
            f"{action} needs a person. A machine may slow a customer down; it "
            f"may not end their business."
        )

    record_row = EnforcementAction.all_objects.create(
        organization=organization,
        finding=finding_row,
        action=action,
        reason=reason[:500],
        applied_by=user,
        applied_at=timezone.now(),
    )
    _carry_out(organization=organization, finding_row=finding_row, action=action, reason=reason)

    logger.info(
        "enforcement_applied",
        organization_id=str(organization.public_id),
        action=action,
        automatic=user is None,
        kind=getattr(finding_row, "kind", ""),
    )
    return record_row


def _carry_out(*, organization: Any, finding_row: Any, action: str, reason: str) -> None:
    """Make the action real, at the level the problem is at."""
    from apps.campaigns import services as campaign_services
    from apps.messaging.models import MailboxConnection, MailboxStatus

    if action == Action.SENDING_PAUSED:
        mailbox = getattr(finding_row, "mailbox", None)
        if mailbox is not None:
            # The mailbox, not the organization: a complaint rate belongs to
            # one sender, and stopping the others is a false positive of its
            # own.
            MailboxConnection.all_objects.filter(pk=mailbox.pk).update(
                status=MailboxStatus.PAUSED,
                last_error=reason[:255],
                updated_at=timezone.now(),
            )
        else:
            MailboxConnection.all_objects.filter(
                organization=organization, status=MailboxStatus.CONNECTED
            ).update(
                status=MailboxStatus.PAUSED,
                last_error=reason[:255],
                updated_at=timezone.now(),
            )

    elif action == Action.CAMPAIGN_PAUSED:
        campaign = getattr(finding_row, "campaign", None)
        if campaign is not None and campaign.status in {"running", "scheduled"}:
            try:
                campaign_services.pause(campaign=campaign, reason=reason)
            except campaign_services.CampaignError:
                # Already paused or finished. Not a failure: the outcome the
                # action wanted is the outcome that holds.
                pass

    elif action == Action.THROTTLED:
        # Halve the daily allowance on every connected mailbox rather than
        # stopping. The point is to slow a stale list down while somebody
        # reconciles it, not to end the campaign.
        for mailbox in MailboxConnection.all_objects.filter(
            organization=organization, status=MailboxStatus.PAUSED
        ) | MailboxConnection.all_objects.filter(
            organization=organization, status=MailboxStatus.CONNECTED
        ):
            reduced = max(10, mailbox.daily_limit // 2)
            MailboxConnection.all_objects.filter(pk=mailbox.pk).update(
                daily_limit=reduced, updated_at=timezone.now()
            )

    # WARNED and REVIEW_REQUESTED change nothing by design. The first is a
    # message; the second is a queue for a person.


def revert(*, action_row: Any, user: Any) -> Any:
    """Undo an action, which is what makes automating it acceptable.

    A person is required. An automatic action that could also be reverted
    automatically would be a loop.
    """
    from apps.messaging.models import MailboxConnection, MailboxStatus

    if action_row.reverted_at is not None:
        return action_row

    action_row.reverted_at = timezone.now()
    action_row.reverted_by = user
    action_row.save(update_fields=["reverted_at", "reverted_by", "updated_at"])

    if action_row.action == Action.SENDING_PAUSED:
        mailbox = getattr(action_row.finding, "mailbox", None)
        rows = (
            MailboxConnection.all_objects.filter(pk=mailbox.pk)
            if mailbox is not None
            else MailboxConnection.all_objects.filter(
                organization=action_row.organization, status=MailboxStatus.PAUSED
            )
        )
        # Back to PENDING, not CONNECTED: the credential was proved before
        # the pause, but the *domain* and the list may have changed and a
        # verification is cheap. 3.2's rule -- a mailbox is connected only
        # when something proved it.
        rows.update(status=MailboxStatus.PENDING, last_error="", updated_at=timezone.now())

    logger.info(
        "enforcement_reverted",
        organization_id=str(action_row.organization.public_id),
        action=action_row.action,
        by=getattr(user, "email", ""),
    )
    return action_row


def handle(*, organization: Any, findings: list[Finding]) -> EnforcementReport:
    """Store findings and act on the ones that justify it."""
    report = EnforcementReport()

    for finding in findings:
        row, is_new = record(organization=organization, finding=finding)
        if is_new:
            report.opened += 1
        else:
            report.repeated += 1

        if finding.severity == Severity.NOTICE:
            apply(
                organization=organization,
                finding_row=row,
                action=Action.WARNED,
                reason=finding.detail,
            )
            report.actions.append(Action.WARNED)
            continue

        if finding.severity == Severity.SERIOUS:
            action = AUTOMATIC_RESPONSE.get(finding.kind, Action.WARNED)
            apply(
                organization=organization,
                finding_row=row,
                action=action,
                reason=finding.detail,
            )
            report.actions.append(action)
            continue

        # Critical. The automatic part stops at a pause; the rest is
        # recorded for a person.
        automatic = AUTOMATIC_RESPONSE.get(finding.kind)
        if automatic is not None:
            apply(
                organization=organization,
                finding_row=row,
                action=automatic,
                reason=finding.detail,
            )
            report.actions.append(automatic)

        recommended = HUMAN_RESPONSE.get(finding.kind, Action.REVIEW_REQUESTED)
        apply(
            organization=organization,
            finding_row=row,
            action=recommended,
            reason=f"Recommended: {finding.detail}",
        )
        report.recommended.append(recommended)

    return report


def sweep(*, organization: Any, now: Any = None) -> EnforcementReport:
    """Run the rate and volume detectors over one organization.

    Content is not checked here: a link cannot become malicious after it is
    sent, so those run before launch where they can block. These are the
    conditions that only exist once mail has gone out.
    """
    from apps.compliance import abuse_detectors as detectors
    from apps.messaging.models import MailboxConnection

    now = now or timezone.now()
    findings: list[Finding] = []

    for mailbox in MailboxConnection.all_objects.filter(organization=organization):
        findings += detectors.check_mailbox_rates(mailbox, now=now)

    findings += detectors.check_opt_out_violations(organization, now=now)
    findings += detectors.check_sending_volume(organization, now=now)

    report = handle(organization=organization, findings=findings)
    _resolve_cleared(organization=organization, findings=findings, now=now)
    return report


def _resolve_cleared(*, organization: Any, findings: list[Finding], now: Any) -> None:
    """Close findings whose condition no longer holds.

    Without this a complaint rate that recovered would keep an open finding
    forever, and the panel would show a problem the customer already fixed --
    which teaches people to ignore the panel.

    The *actions* are not reverted. A pause is undone by a person, because
    the thing that cleared the rate might have been the pause.
    """
    still_open = {finding.fingerprint for finding in findings}
    for row in AbuseFinding.all_objects.filter(
        organization=organization, resolved_at__isnull=True
    ).exclude(kind__in={AbuseKind.MALICIOUS_LINK, AbuseKind.PHISHING_CONTENT}):
        if row.fingerprint not in still_open:
            row.resolve(reason="The condition no longer holds.")


def open_findings(organization: Any) -> Any:
    return AbuseFinding.all_objects.filter(
        organization=organization, resolved_at__isnull=True
    ).order_by("-severity", "-last_seen_at")


def is_sending_paused(organization: Any) -> tuple[bool, str]:
    """Whether an active enforcement action is stopping this customer sending.

    Read by the scheduler before a pass. Checked here rather than inferred
    from mailbox status so the *reason* travels with the answer -- a campaign
    that silently sends nothing is a support ticket.
    """
    action = (
        EnforcementAction.all_objects.filter(
            organization=organization,
            action__in={Action.SENDING_PAUSED, Action.SUSPENDED},
            reverted_at__isnull=True,
        )
        .order_by("-applied_at")
        .first()
    )
    if action is None:
        return False, ""
    return True, action.reason


__all__ = [
    "AUTOMATIC_RESPONSE",
    "HUMAN_RESPONSE",
    "EnforcementReport",
    "apply",
    "handle",
    "is_sending_paused",
    "open_findings",
    "record",
    "revert",
    "sweep",
]
