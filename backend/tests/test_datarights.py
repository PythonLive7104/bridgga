"""Export, deletion and the beat schedule (PRD sections 120-122).

What these defend.

**The export is an allow-list, and a new model cannot slip past it.** Every
tenant model is either exported or excluded *with a reason*; a secret never
appears in the file; and one workspace's export never contains another's rows.

**Deletion removes everything, in a workspace populated in every table.** The
generic builder from the isolation suite fills every tenant model, which is
what proves the PROTECT foreign keys do not strand a half-deleted tenant, and
that a neighbouring workspace is untouched.

**Credentials go first**, so a failure partway never leaves a secret behind.

**A schedule that points at nothing is a bug.** Before this file nothing was
scheduled at all.
"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.common.managers import tenant_model_classes
from apps.common.tenancy import unscoped
from apps.datarights import deletion, export
from apps.datarights.models import (
    DataExport,
    DeletionReceipt,
    DeletionRequest,
    DeletionStatus,
    ExportStatus,
)
from apps.datarights.tasks import run_due_deletions, run_export
from apps.organizations.models import Membership, Organization
from apps.organizations.roles import Role
from tests.test_tenant_isolation import _build_row, _covered_models


def _populate(organization: Organization) -> None:
    from model_bakery import baker

    from apps.billing.models import Plan

    for model in _covered_models():
        label = model._meta.label
        if label in {"datarights.DataExport", "datarights.DeletionRequest"}:
            continue
        if label == "billing.Subscription":
            # A plan's tier is unique and plans are shared between workspaces,
            # so a second workspace must reuse the first one's rather than have
            # bakery invent a plan that collides with it.
            with unscoped():
                plan = Plan.objects.first() or baker.make(Plan)
                baker.make(model, organization=organization, plan=plan)
            continue
        _build_row(model, organization)


def _count(organization: Organization) -> dict[str, int]:
    with unscoped():
        return {
            m._meta.label: m.all_objects.filter(organization=organization).count()
            for m in tenant_model_classes()
        }


def _zip_of(row: DataExport) -> zipfile.ZipFile:
    from django.core.files.storage import default_storage

    with default_storage.open(row.storage_key, "rb") as fh:
        return zipfile.ZipFile(io.BytesIO(fh.read()))


@pytest.fixture(autouse=True)
def _media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


# --------------------------------------------------------------------------- #
# Export
# --------------------------------------------------------------------------- #


def test_every_tenant_model_is_exported_or_excluded_with_a_reason():
    assert export.uncovered_models() == [], (
        "A tenant model is in neither EXPORTED nor EXCLUDED. Decide which, and say why."
    )
    for label, reason in export.EXCLUDED.items():
        assert len(reason) > 20, f"{label} is excluded without a real reason"
    assert not (export.EXPORTED & set(export.EXCLUDED))


def test_no_exported_field_looks_like_a_secret():
    for model in tenant_model_classes():
        if model._meta.label in export.EXPORTED:
            for name in export.exported_field_names(model):
                assert not export.SECRET_FIELD.search(name), f"{model._meta.label}.{name}"


@pytest.mark.django_db
def test_an_export_contains_this_workspace_only_and_no_secrets(
    organization, other_organization, owner
):
    _populate(organization)
    _populate(other_organization)

    from apps.messaging.models import MailboxConnection

    with unscoped():
        box = MailboxConnection.all_objects.filter(organization=organization).first()
        box.set_secret("hunter2-super-secret")
        box.save()
        theirs = MailboxConnection.all_objects.filter(organization=other_organization).first()
        theirs_email = theirs.email_address

    with unscoped():
        row = DataExport.all_objects.create(organization=organization, requested_by=owner)
    assert run_export(row.pk) == "ready"
    with unscoped():
        row.refresh_from_db()
    assert row.status == ExportStatus.READY and row.expires_at is not None

    archive = _zip_of(row)
    blob = b"".join(archive.read(n) for n in archive.namelist())
    assert b"hunter2-super-secret" not in blob
    assert box.secret_encrypted.encode() not in blob
    assert theirs_email.encode() not in blob, "another workspace's data is in this export"

    manifest = json.loads(archive.read("manifest.json"))
    assert manifest["not_included"] == export.EXCLUDED
    for label, n in manifest["counts"].items():
        assert len(json.loads(archive.read(f"data/{label}.json"))) == n
    assert manifest["counts"]["messaging.MailboxConnection"] == 1


@pytest.mark.django_db
def test_an_expired_export_is_deleted_from_storage(organization, owner):
    from django.core.files.storage import default_storage

    from apps.datarights.tasks import expire_exports

    with unscoped():
        row = DataExport.all_objects.create(organization=organization, requested_by=owner)
    run_export(row.pk)
    with unscoped():
        row.refresh_from_db()
        key = row.storage_key
        DataExport.all_objects.filter(pk=row.pk).update(
            expires_at=timezone.now() - timedelta(hours=1)
        )
    assert default_storage.exists(key)
    assert expire_exports() == 1
    assert not default_storage.exists(key)


# --------------------------------------------------------------------------- #
# Deletion
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
def test_confirmation_needs_the_exact_name(organization, owner):
    with pytest.raises(deletion.DeletionError):
        deletion.request_deletion(
            organization=organization, by=owner, confirm_name="acme logistics"
        )
    with unscoped():
        assert not DeletionRequest.all_objects.exists()


@pytest.mark.django_db
def test_nothing_is_deleted_during_the_grace_period_and_it_can_be_cancelled(organization, owner):
    _populate(organization)
    before = _count(organization)
    deletion.request_deletion(organization=organization, by=owner, confirm_name=organization.name)

    with pytest.raises(deletion.DeletionError):  # one live request at a time
        deletion.request_deletion(
            organization=organization, by=owner, confirm_name=organization.name
        )

    assert run_due_deletions() == {"deleted": 0, "failed": 0}
    assert _count(organization) == {**before, "datarights.DeletionRequest": 1}

    assert deletion.cancel_deletion(organization=organization) is True
    with unscoped():
        assert DeletionRequest.all_objects.get().status == DeletionStatus.CANCELLED
    # Cancelled means a new request can be made later.
    deletion.request_deletion(organization=organization, by=owner, confirm_name=organization.name)


@pytest.mark.django_db
def test_deleting_a_fully_populated_workspace_removes_all_of_it_and_only_it(
    organization, other_organization, owner
):
    _populate(organization)
    _populate(other_organization)
    neighbours = _count(other_organization)
    pk, public_id = organization.pk, organization.public_id

    deletion.request_deletion(organization=organization, by=owner, confirm_name=organization.name)
    with unscoped():
        DeletionRequest.all_objects.update(execute_after=timezone.now() - timedelta(minutes=1))

    assert run_due_deletions() == {"deleted": 1, "failed": 0}

    assert not Organization.objects.filter(pk=pk).exists()
    leftovers = {k: v for k, v in _count(organization).items() if v}
    assert leftovers == {}, f"rows survived deletion: {leftovers}"
    assert _count(other_organization) == neighbours, "deleting one workspace touched another"
    assert Organization.objects.filter(pk=other_organization.pk).exists()

    receipt = DeletionReceipt.objects.get(organization_public_id=public_id)
    assert receipt.organization_name == "Acme Logistics"
    assert receipt.requested_by_email == owner.email
    assert receipt.row_counts["messaging.MailboxConnection"] == 1
    # Counts and dates, never content.
    assert "Logistics" not in json.dumps(receipt.row_counts)


@pytest.mark.django_db
def test_credentials_are_revoked_even_if_the_deletion_fails(organization, owner, monkeypatch):
    from apps.messaging.models import MailboxConnection

    _populate(organization)
    with unscoped():
        box = MailboxConnection.all_objects.filter(organization=organization).first()
        box.set_secret("still-here")
        box.save()

    req = deletion.request_deletion(
        organization=organization, by=owner, confirm_name=organization.name
    )

    def boom(_org):
        raise deletion.DeletionError("simulated")

    monkeypatch.setattr(deletion, "_clear_models", boom)
    with pytest.raises(deletion.DeletionError):
        deletion.execute(req)

    with unscoped():
        box.refresh_from_db()
        assert box.secret_encrypted == "" and box.webhook_secret_encrypted == ""
        req.refresh_from_db()
        assert req.status == DeletionStatus.FAILED and "simulated" in req.error
    assert Organization.objects.filter(pk=organization.pk).exists()


# --------------------------------------------------------------------------- #
# A person
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
def test_the_only_owner_cannot_close_their_login(organization, owner):
    with pytest.raises(deletion.DeletionError, match="only owner"):
        deletion.delete_account(user=owner, confirm_email=owner.email)
    owner.refresh_from_db()
    assert owner.is_active


@pytest.mark.django_db
def test_closing_a_login_scrubs_the_person_and_keeps_the_record(organization, owner, make_member):
    second = make_member(organization, Role.OWNER).user
    old = second.email
    with pytest.raises(deletion.DeletionError):
        deletion.delete_account(user=second, confirm_email="wrong@example.test")

    deletion.delete_account(user=second, confirm_email=old.upper())

    second.refresh_from_db()
    assert second.is_active is False
    assert old not in second.email and second.email.endswith("@deleted.invalid")
    assert not second.has_usable_password()
    with unscoped():
        assert not Membership.all_objects.filter(user=second).exists()
        assert Membership.all_objects.filter(user=owner).exists()


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
def test_export_api_round_trip_and_role_gate(
    organization,
    other_organization,
    owner,
    make_member,
    auth_client,
    django_capture_on_commit_callbacks,
):
    viewer = make_member(organization, Role.VIEWER).user
    mine = auth_client(owner, organization)

    assert auth_client(viewer, organization).post("/api/v1/data/exports").status_code == 403

    with django_capture_on_commit_callbacks(execute=True):
        created = mine.post("/api/v1/data/exports")
    assert created.status_code == 202
    listing = mine.get("/api/v1/data/exports").json()
    assert listing["results"][0]["status"] == "ready"  # eager Celery in tests
    assert "audit.AuditLog" in listing["not_included"]

    export_id = listing["results"][0]["id"]
    got = mine.get(f"/api/v1/data/exports/{export_id}/download")
    assert got.status_code == 200 and got["Content-Type"] == "application/zip"
    zipfile.ZipFile(io.BytesIO(b"".join(got.streaming_content)))

    # Another workspace's owner cannot fetch it, by id or otherwise.
    with unscoped():
        rival = Membership.all_objects.get(organization=other_organization, role=Role.OWNER).user
    stranger = auth_client(rival, other_organization)
    assert stranger.get(f"/api/v1/data/exports/{export_id}/download").status_code == 404
    # Nor does it appear in their list, nor does their deletion status show ours.
    assert stranger.get("/api/v1/data/exports").json()["results"] == []
    auth_client(owner, organization).post(
        "/api/v1/data/deletion", {"confirm_name": organization.name}, format="json"
    )
    assert stranger.get("/api/v1/data/deletion").json() == {"scheduled": False}


@pytest.mark.django_db
def test_deletion_api_only_the_owner_can_ask_everyone_can_see(
    organization, owner, make_member, auth_client
):
    admin = make_member(organization, Role.ADMIN).user
    viewer = make_member(organization, Role.VIEWER).user

    assert (
        auth_client(admin, organization)
        .post("/api/v1/data/deletion", {"confirm_name": organization.name}, format="json")
        .status_code
        == 403
    )

    bad = auth_client(owner, organization).post(
        "/api/v1/data/deletion", {"confirm_name": "nope"}, format="json"
    )
    assert bad.status_code == 400

    ok = auth_client(owner, organization).post(
        "/api/v1/data/deletion", {"confirm_name": organization.name}, format="json"
    )
    assert ok.status_code == 202 and ok.json()["scheduled"] is True

    seen = auth_client(viewer, organization).get("/api/v1/data/deletion").json()
    assert seen["scheduled"] is True
    assert auth_client(viewer, organization).delete("/api/v1/data/deletion").status_code == 403

    assert (
        auth_client(owner, organization).delete("/api/v1/data/deletion").json()["scheduled"]
        is False
    )


@pytest.mark.django_db
def test_account_deletion_api(organization, owner, make_member, auth_client):
    second = make_member(organization, Role.OWNER).user
    client = auth_client(second)
    assert (
        client.post("/api/v1/account/deletion", {"confirm_email": "x"}, format="json").status_code
        == 400
    )
    ok = client.post("/api/v1/account/deletion", {"confirm_email": second.email}, format="json")
    assert ok.status_code == 200 and ok.json() == {"deleted": True}


# --------------------------------------------------------------------------- #
# The schedule
# --------------------------------------------------------------------------- #


def test_every_scheduled_task_exists():
    from config.celery import app

    app.loader.import_default_modules()
    from django.conf import settings

    assert settings.CELERY_BEAT_SCHEDULE, (
        "nothing is scheduled; a deployed instance would do nothing"
    )
    for name, entry in settings.CELERY_BEAT_SCHEDULE.items():
        assert entry["task"] in app.tasks, f"{name} schedules {entry['task']}, which does not exist"
        assert entry["schedule"] >= 60, f"{name} runs more than once a minute"


def test_the_senders_and_receivers_are_on_the_clock():
    """The tasks whose absence would silently stop the product working."""
    from django.conf import settings

    scheduled = {e["task"] for e in settings.CELERY_BEAT_SCHEDULE.values()}
    for must in (
        "apps.campaigns.tasks.run_scheduler",
        "apps.messaging.tasks.sync_all_replies",
        "apps.messaging.tasks.classify_pending_replies",
        "apps.meetings.tasks.send_meeting_reminders",
        "apps.analytics.tasks.snapshot_all",
        "apps.datarights.tasks.run_due_deletions",
    ):
        assert must in scheduled, f"{must} is never run"


_ = Any
