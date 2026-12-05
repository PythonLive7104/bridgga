"""Deleting an organization, and deleting a person (PRD section 121).

## The flow

1. **Confirmation** -- the owner types the workspace's name. Not a checkbox:
   nobody types a name by reflex.
2. **Grace period** -- 14 days, cancellable at any point. The workspace keeps
   working, because pausing it would itself be a consequence nobody asked for.
3. **Revoke integrations** -- stored mailbox and calendar credentials are blanked
   and committed *before* anything else, so if a later step fails the
   secrets are already gone.
4. **Delete** -- every tenant table, in dependency order, then the organization.
5. **Keep the minimum** -- a ``DeletionReceipt`` (counts and dates, no content).
6. **Confirm** -- an email to whoever asked.

## Why deletion is a loop and not ``organization.delete()``

Several foreign keys are ``PROTECT`` on purpose (a stage cannot be deleted from
under an open deal). A single cascade from the organization trips over them.
So each tenant model is cleared in passes, retrying whatever a protecting row
still holds, until a pass makes no progress -- at which point it raises rather
than leave a half-deleted tenant.

## What is not kept, and what is not built

Teammates' *user accounts* are not deleted with the workspace: a person may
belong to several. Deleting your own login is a separate request
(``delete_account``). When billing is real (Phase 4.8) invoices will have to be
retained for tax; there are none to retain yet.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import structlog
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import ProtectedError, RestrictedError
from django.utils import timezone

from apps.common.managers import tenant_model_classes
from apps.common.tenancy import unscoped
from apps.datarights.models import (
    DataExport,
    DeletionReceipt,
    DeletionRequest,
    DeletionStatus,
)

logger = structlog.get_logger(__name__)

GRACE = timedelta(days=14)

RETAINED = (
    "A receipt: the workspace's name, who asked, the dates, and how many records of "
    "each kind were removed. No customer content. Payment records (receipt numbers, "
    "dates, amounts and the billing name and tax id) are kept because accounting and "
    "tax rules require it; no card details are kept."
)


def _billing_records(organization: Any) -> dict[str, Any]:
    from apps.billing.models import BillingProfile, Payment, PaymentStatus

    with unscoped():
        profile = BillingProfile.all_objects.filter(organization=organization).first()
        paid = Payment.all_objects.filter(
            organization=organization, status=PaymentStatus.SUCCEEDED
        ).select_related("plan")
        return {
            "billed_to": {
                "legal_name": profile.legal_name if profile else "",
                "tax_id": profile.tax_id if profile else "",
                "address": profile.address if profile else "",
            },
            "receipts": [
                {
                    "receipt_number": p.receipt_number,
                    "paid_at": p.paid_at.isoformat() if p.paid_at else None,
                    "amount_minor": p.amount_minor,
                    "currency": p.currency,
                    "plan": p.plan.name,
                }
                for p in paid
            ],
        }


class DeletionError(Exception):
    """A refusal the caller can show to a person."""


# --------------------------------------------------------------------------- #
# Organization
# --------------------------------------------------------------------------- #


def request_deletion(*, organization: Any, by: Any, confirm_name: str) -> DeletionRequest:
    if (confirm_name or "").strip() != organization.name:
        raise DeletionError("Type the workspace's name exactly to confirm.")
    with unscoped():
        if DeletionRequest.all_objects.filter(
            organization=organization, status=DeletionStatus.PENDING
        ).exists():
            raise DeletionError("Deletion is already scheduled for this workspace.")
        req = DeletionRequest.all_objects.create(
            organization=organization,
            requested_by=by,
            requested_by_email=by.email,
            execute_after=timezone.now() + GRACE,
        )
    _email(
        by.email,
        f"Deletion scheduled for {organization.name}",
        f"{organization.name} and everything in it will be permanently deleted on or after "
        f"{req.execute_after:%d %B %Y}.\n\nIf you did not mean this, cancel it under "
        f"Settings > Your data before then. Nothing can be recovered afterwards.\n"
        f"Want a copy first? Request an export from the same page.",
    )
    return req


def cancel_deletion(*, organization: Any) -> bool:
    with unscoped():
        updated = DeletionRequest.all_objects.filter(
            organization=organization, status=DeletionStatus.PENDING
        ).update(status=DeletionStatus.CANCELLED, cancelled_at=timezone.now())
    return bool(updated)


def due_requests(now=None) -> list[DeletionRequest]:
    with unscoped():
        return list(
            DeletionRequest.all_objects.select_related("organization").filter(
                status=DeletionStatus.PENDING, execute_after__lte=now or timezone.now()
            )
        )


def _revoke_integrations(organization: Any) -> None:
    from apps.meetings.models import CalendarConnection
    from apps.messaging.models import MailboxConnection

    with unscoped(), transaction.atomic():
        for model in (MailboxConnection, CalendarConnection):
            model.all_objects.filter(organization=organization).update(
                secret_encrypted="", webhook_secret_encrypted=""
            )


def _clear_models(organization: Any) -> dict[str, int]:
    pending = list(tenant_model_classes())
    counts: dict[str, int] = {}
    for m in pending:
        counts[m._meta.label] = m.all_objects.filter(organization=organization).count()

    while pending:
        progressed = False
        for model in list(pending):
            try:
                with transaction.atomic():
                    model.all_objects.filter(organization=organization).delete()
            except (ProtectedError, RestrictedError):
                continue
            pending.remove(model)
            progressed = True
        if not progressed:
            raise DeletionError("Could not clear: " + ", ".join(m._meta.label for m in pending))
    return {k: v for k, v in counts.items() if v}


def execute(request: DeletionRequest) -> DeletionReceipt:
    """Carry out one due request. Raises, and records why, if it cannot."""
    organization = request.organization
    try:
        _revoke_integrations(organization)
        billing_records = _billing_records(organization)
        with unscoped():
            for export in DataExport.all_objects.filter(organization=organization):
                from apps.datarights.export import remove_file

                remove_file(export)
            with transaction.atomic():
                counts = _clear_models(organization)
                public_id, name = organization.public_id, organization.name
                organization.delete()
                receipt = DeletionReceipt.objects.create(
                    organization_public_id=public_id,
                    organization_name=name,
                    requested_by_email=request.requested_by_email,
                    requested_at=request.created_at,
                    completed_at=timezone.now(),
                    row_counts=counts,
                    billing_records=billing_records,
                    retained=RETAINED,
                )
    except Exception as exc:
        with unscoped():
            DeletionRequest.all_objects.filter(pk=request.pk).update(
                status=DeletionStatus.FAILED, error=f"{type(exc).__name__}: {exc}"[:300]
            )
        logger.error("deletion_failed", error=type(exc).__name__)
        raise

    _email(
        request.requested_by_email,
        f"{receipt.organization_name} has been deleted",
        f"{receipt.organization_name} and its data were permanently deleted on "
        f"{receipt.completed_at:%d %B %Y}.\n\nWhat we kept: {RETAINED}",
    )
    logger.info("organization_deleted", rows=sum(counts.values()))
    return receipt


def _email(to: str, subject: str, body: str) -> None:
    if not to:
        return
    try:
        send_mail(subject, body, None, [to], fail_silently=False)
    except Exception as exc:
        logger.warning("deletion_email_failed", error=type(exc).__name__)


# --------------------------------------------------------------------------- #
# Person
# --------------------------------------------------------------------------- #


def delete_account(*, user: Any, confirm_email: str) -> None:
    """Close one person's login and scrub their identity.

    The row is anonymized rather than deleted: other people's records point at
    it (a deal's owner, a task's assignee) and removing it would either cascade
    through their work or be refused.
    """
    from apps.audit.models import AuditLog
    from apps.organizations.models import Membership
    from apps.organizations.roles import Role

    if (confirm_email or "").strip().lower() != user.email.lower():
        raise DeletionError("Type your email address exactly to confirm.")

    with unscoped():
        owned = Membership.all_objects.filter(user=user, role=Role.OWNER, is_active=True)
        stuck = []
        for m in owned.select_related("organization"):
            others = Membership.all_objects.filter(
                organization=m.organization, role=Role.OWNER, is_active=True
            ).exclude(user=user)
            if not others.exists():
                stuck.append(m.organization.name)
        if stuck:
            raise DeletionError(
                "You are the only owner of: "
                + ", ".join(stuck)
                + ". Make someone else an owner, or delete the workspace, first."
            )

        old_email = user.email
        with transaction.atomic():
            Membership.all_objects.filter(user=user).delete()
            AuditLog.all_objects.filter(actor=user).update(actor_email="")
            _drop_login_records(user)
            user.email = f"deleted-{user.pk}@deleted.invalid"
            user.first_name = ""
            user.last_name = ""
            user.is_active = False
            user.set_unusable_password()
            user.save()
    _email(
        old_email,
        "Your Bridgga account was deleted",
        "Your account has been closed and your details removed.",
    )


def _drop_login_records(user: Any) -> None:
    """Remove allauth's copies of the email and any linked social logins."""
    from allauth.account.models import EmailAddress

    EmailAddress.objects.filter(user=user).delete()
    try:
        from allauth.socialaccount.models import SocialAccount

        SocialAccount.objects.filter(user=user).delete()
    except Exception as exc:  # socialaccount may be disabled
        logger.info("social_accounts_skipped", error=type(exc).__name__)


__all__ = [
    "GRACE",
    "DeletionError",
    "cancel_deletion",
    "delete_account",
    "due_requests",
    "execute",
    "request_deletion",
    "settings",
]
