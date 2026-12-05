"""Notifications (PRD section 73).

Four rules.

**Addressed to a person, gated by what they may see.** A viewer is not told a
mailbox is failing; a person never reads another person's bell.

**Never ring twice.** The code that emits is retried and re-run, so the same
event must produce one notification.

**Email is a choice with sensible defaults**, and an email-only choice does not
put a row in the bell.

**Emitting never breaks the thing that emitted.**
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from django.core import mail

from apps.common.tenancy import unscoped
from apps.notifications.models import Kind, Notification, NotificationPreference
from apps.notifications.service import notify
from apps.notifications.tasks import send_notification_email
from apps.organizations.roles import Role


def _rows(user: Any) -> list[Notification]:
    with unscoped():
        return list(Notification.all_objects.filter(user=user))


@pytest.mark.django_db
def test_people_are_told_only_what_their_role_may_see(organization, owner, make_member):
    viewer = make_member(organization, Role.VIEWER).user
    rep = make_member(organization, Role.SALES_REP).user

    notify(
        organization=organization,
        kind=Kind.INTEGRATION_ERROR,
        title="Mailbox down",
        link="/integrations",
    )
    assert len(_rows(owner)) == 1
    assert _rows(viewer) == []  # no integration.manage
    assert _rows(rep) == []

    notify(organization=organization, kind=Kind.MEETING, title="Booked", link="/meetings")
    assert len(_rows(rep)) == 1  # pipeline.view


@pytest.mark.django_db
def test_the_same_event_notifies_once(organization, owner):
    for _ in range(3):
        notify(organization=organization, kind=Kind.REPLY, title="x replied", dedupe_key="reply:1")
    assert len(_rows(owner)) == 1


@pytest.mark.django_db
def test_another_workspace_is_never_told(organization, other_organization, owner):
    notify(organization=other_organization, kind=Kind.MEETING, title="Not yours")
    assert _rows(owner) == []


@pytest.mark.django_db
def test_defaults_email_a_hot_lead_but_not_a_reply(
    organization, owner, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        notify(organization=organization, kind=Kind.REPLY, title="just a reply")
        notify(organization=organization, kind=Kind.HOT_LEAD, title="hot one", dedupe_key="h")
    assert [m.subject for m in mail.outbox] == ["hot one"]


@pytest.mark.django_db
def test_an_email_only_choice_is_not_in_the_bell(
    organization, owner, auth_client, django_capture_on_commit_callbacks
):
    with unscoped():
        NotificationPreference.all_objects.create(
            organization=organization, user=owner, kind=Kind.MEETING, in_app=False, email=True
        )
    with django_capture_on_commit_callbacks(execute=True):
        notify(organization=organization, kind=Kind.MEETING, title="Booked")
    assert len(mail.outbox) == 1
    body = auth_client(owner, organization).get("/api/v1/notifications").json()
    assert body["results"] == [] and body["unread"] == 0


@pytest.mark.django_db
def test_turning_everything_off_creates_nothing(organization, owner):
    with unscoped():
        NotificationPreference.all_objects.create(
            organization=organization, user=owner, kind=Kind.MEETING, in_app=False, email=False
        )
    assert notify(organization=organization, kind=Kind.MEETING, title="Booked") == 0
    assert _rows(owner) == []


@pytest.mark.django_db
def test_an_email_is_sent_once_even_if_the_task_runs_twice(organization, owner):
    notify(organization=organization, kind=Kind.REPLY, title="r")
    pk = _rows(owner)[0].pk
    assert send_notification_email(pk) is True
    assert send_notification_email(pk) is False
    assert len(mail.outbox) == 1
    assert "/notifications" in mail.outbox[0].body or "http" in mail.outbox[0].body


@pytest.mark.django_db
def test_notify_never_raises(organization, owner):
    assert notify(organization=organization, kind="not-a-kind", title="x") == 0
    assert (
        notify(organization=organization, kind=Kind.REPLY, title="x", link="https://evil.example")
        == 0
    )
    assert _rows(owner) == []


@pytest.mark.django_db
def test_the_api_lists_reads_and_isolates(
    organization, owner, make_member, auth_client: Callable[..., Any]
):
    teammate = make_member(organization, Role.ADMIN).user
    notify(organization=organization, kind=Kind.MEETING, title="Booked", link="/meetings")
    mine = auth_client(owner, organization)
    theirs = auth_client(teammate, organization)

    data = mine.get("/api/v1/notifications").json()
    assert data["unread"] == 1 and data["results"][0]["title"] == "Booked"

    # A teammate cannot mark my notification read.
    nid = data["results"][0]["id"]
    assert theirs.post(f"/api/v1/notifications/{nid}/read").status_code == 404
    assert mine.get("/api/v1/notifications").json()["unread"] == 1

    assert mine.post(f"/api/v1/notifications/{nid}/read").json()["marked_read"] == 1
    assert mine.get("/api/v1/notifications").json()["unread"] == 0
    assert mine.get("/api/v1/notifications?unread=1").json()["results"] == []


@pytest.mark.django_db
def test_preferences_round_trip_and_reject_nonsense(organization, owner, auth_client):
    client = auth_client(owner, organization)
    prefs = client.get("/api/v1/notifications/preferences").json()["preferences"]
    assert {p["kind"] for p in prefs} == set(Kind.values)
    assert next(p for p in prefs if p["kind"] == "hot_lead")["email"] is True
    assert next(p for p in prefs if p["kind"] == "reply")["email"] is False

    ok = client.put(
        "/api/v1/notifications/preferences",
        {"preferences": [{"kind": "reply", "in_app": True, "email": True}]},
        format="json",
    )
    assert ok.status_code == 200
    assert next(p for p in ok.json()["preferences"] if p["kind"] == "reply")["email"] is True

    for bad in (
        {"preferences": [{"kind": "nope", "in_app": True, "email": True}]},
        {"preferences": [{"kind": "reply", "in_app": "yes", "email": True}]},
        {"preferences": "x"},
    ):
        assert (
            client.put("/api/v1/notifications/preferences", bad, format="json").status_code == 400
        )


@pytest.mark.django_db
def test_unauthenticated_is_refused(api_client):
    assert api_client.get("/api/v1/notifications").status_code in {401, 403}


@pytest.mark.django_db
def test_a_person_in_two_workspaces_sees_each_bell_separately(
    organization, other_organization, owner, make_member, auth_client
):
    both = make_member(other_organization, Role.ADMIN, user=owner).user
    notify(organization=organization, kind=Kind.MEETING, title="In Acme")
    notify(organization=other_organization, kind=Kind.MEETING, title="In Rival")

    acme = auth_client(both, organization).get("/api/v1/notifications").json()
    rival = auth_client(both, other_organization).get("/api/v1/notifications").json()
    assert [r["title"] for r in acme["results"]] == ["In Acme"]
    assert [r["title"] for r in rival["results"]] == ["In Rival"]

    # Preferences are per workspace too.
    auth_client(both, organization).put(
        "/api/v1/notifications/preferences",
        {"preferences": [{"kind": "meeting", "in_app": False, "email": False}]},
        format="json",
    )
    other = auth_client(both, other_organization).get("/api/v1/notifications/preferences").json()
    assert next(p for p in other["preferences"] if p["kind"] == "meeting")["in_app"] is True
