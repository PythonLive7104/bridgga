"""The critical end-to-end journey (PRD section 107).

Eighteen steps, from a stranger signing up to the money they paid appearing
in analytics. One test, run in CI on every merge.

## Why this exists when 1535 other tests pass

Not because the joins are untested. Breaking one deliberately -- making a
reply-opened opportunity drop its campaign -- fails eight existing tests
across `test_pipeline`, `test_revenue` and `test_analytics`, and fails this
one too. The service-level coverage is real.

What this adds is the **API contract between the steps**, which nothing else
walks end to end. Writing it surfaced four mismatches that 1535 passing tests
did not:

* the company analysis and the prospect research both answer **202** and do
  the work on a worker, so a client has to read the result back rather than
  trust the response body;
* enrolling takes `person_ids`, and the id a client holds comes from the
  prospect row's `contact`, not from the prospect itself;
* the message list is cursor-paginated and has no `count`, while the
  prospect and conversation lists are page-numbered and do.

None of those is a bug. Each is a thing a client gets wrong on its first
attempt, and until this test existed nothing in CI would have noticed if one
of them changed.

So the assertions are about the **identity** of what flows through, not that
each step returns 200: the opportunity's campaign is *the campaign created in
step 9*, the meeting attaches to *that* opportunity, the revenue in analytics
is *the amount recorded in step 17*. A step returning a plausible object
belonging to nothing passes a smoke test and fails here.

The second thing it adds is one named failure point. A regression anywhere in
the chain reports as `step 'book the meeting' returned 400` rather than as
eight assertion errors in three files.

## Through the API, because that is the contract

Almost every step is an HTTP call a real client would make, which also puts
serialisation, permissions and tenant scoping on the path. Two steps have no
API and say so where they happen:

* **sending** is a worker tick (`scheduler.send_one`), driven by Celery beat
  rather than by a request;
* **seeding the prospect pool** stands in for discovery, which ranks with
  Postgres full-text search and is skipped on SQLite (ADR 0006). The search
  *API* is still exercised, against those rows.

## Nothing real is contacted

The AI provider is the stub (`config.settings.test` pins it, and
`_no_accidental_spend` fails any test that reaches for a paid one). The email
provider is a fake that returns the Message-ID it was handed. The website
crawler is replaced. A test that spent money or sent mail on every merge
would be turned off within a week.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import time as clock
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from apps.common.tenancy import tenant_context, unscoped

pytestmark = [pytest.mark.django_db, pytest.mark.e2e]

WEBHOOK_SECRET = "whsec_" + base64.b64encode(b"journey-signing-secret").decode()
HOME = "https://harmattanfleet.example/"
SITE_TEXT = (
    "Harmattan Fleet builds telematics for African haulage operators. "
    "We sell to logistics companies in Nigeria and Ghana running fleets of "
    "twenty vehicles or more. Our buyers are operations and fleet managers."
)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def sign(body: bytes) -> dict[str, str]:
    """A provider's webhook signature, the way the real one is formed."""
    stamp = int(time.time())
    key = base64.b64decode(WEBHOOK_SECRET[len("whsec_") :])
    signed = b".".join([b"msg_in", str(stamp).encode(), body])
    digest = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    return {
        "svix-id": "msg_in",
        "svix-timestamp": str(stamp),
        "svix-signature": f"v1,{digest}",
    }


class FakeEmail:
    """An email provider that accepts everything and sends nothing."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def verify(self, mailbox: Any) -> None:
        pass

    def send(self, **kwargs: Any) -> str:
        self.sent.append(kwargs)
        return kwargs.get("headers", {}).get("Message-ID", "<fallback@example>")


def workday(after: Any = None) -> Any:
    """A moment the scheduler will actually send at."""
    from apps.campaigns import scheduler

    zone = ZoneInfo("Africa/Lagos")
    moment = (after or timezone.now()).astimezone(zone).replace(
        minute=0, second=0, microsecond=0
    ) + timedelta(hours=1)
    while moment.weekday() not in scheduler.RECIPIENT_DAYS or not (
        scheduler.RECIPIENT_HOURS_START <= moment.time() <= scheduler.RECIPIENT_HOURS_END
    ):
        moment += timedelta(hours=1)
    return moment


def ok(response: Any, *, step: str, expect: int = 200) -> Any:
    """Assert a step succeeded, and say which one if it did not.

    An eighteen-step test that fails with "assert 400 == 200" and no context
    is a test somebody deletes.
    """
    assert response.status_code == expect, (
        f"step {step!r} returned {response.status_code}: "
        f"{getattr(response, 'content', b'')[:400]!r}"
    )
    return response.json() if response.content else {}


@pytest.fixture
def no_crawl(monkeypatch: Any) -> None:
    """Replace the website fetcher. The journey must touch no network."""
    from apps.intelligence import agents
    from apps.intelligence.models import SnapshotStatus, WebsiteSnapshot

    def fake_capture(*, organization: Any, url: str) -> WebsiteSnapshot:
        with tenant_context(organization=organization):
            return WebsiteSnapshot.objects.create(
                organization=organization,
                requested_url=url,
                final_url=url,
                status=SnapshotStatus.OK,
                title="Harmattan Fleet",
                text=SITE_TEXT,
                internal_links=[],
            )

    monkeypatch.setattr(agents, "capture_snapshot", fake_capture)


@pytest.fixture(autouse=True)
def regional_policies() -> None:
    from apps.compliance.policy_seed import seed_policies

    seed_policies()


# --------------------------------------------------------------------------- #
# The journey
# --------------------------------------------------------------------------- #


def test_signup_through_revenue_appears_in_analytics(
    api_client: Any, settings: Any, no_crawl: None
) -> None:
    """Section 107's eighteen steps, in order, asserting the joins."""
    from apps.campaigns import scheduler
    from apps.campaigns.models import Message
    from apps.companies import services as company_services
    from apps.contacts import services as contact_services
    from apps.leads import services as lead_services
    from apps.messaging.models import MailboxConnection, MailboxProvider, MailboxStatus
    from apps.organizations.models import Organization

    settings.ACCOUNT_EMAIL_VERIFICATION = "none"
    email_provider = FakeEmail()

    # --- 1. Signup ---------------------------------------------------------
    ok(
        api_client.post(
            "/auth/browser/v1/auth/signup",
            {"email": "ada@harmattanfleet.example", "password": "a-long-enough-passphrase"},
            format="json",
        ),
        step="signup",
    )

    # --- 2. Create organization -------------------------------------------
    created = ok(
        api_client.post(
            "/api/v1/organizations",
            {"name": "Harmattan Fleet", "country": "NG", "timezone_name": "Africa/Lagos"},
            format="json",
        ),
        step="create organization",
        expect=201,
    )
    org_id = created["id"]
    api_client.credentials(HTTP_X_ORGANIZATION=org_id)

    with unscoped():
        organization = Organization.objects.get(public_id=org_id)

    # --- 3 and 4. Enter website, AI analyses the company -------------------
    # 202: the crawl and the model call are queued. Celery runs eagerly under
    # the test settings, so the work is done by the time this returns -- but
    # the response is the profile as it was *before*, which is why the result
    # is read back rather than asserted on here.
    ok(
        api_client.post(
            "/api/v1/intelligence/company-profile/analyze",
            {"website": HOME},
            format="json",
        ),
        step="analyse company website",
        expect=202,
    )
    profile = ok(
        api_client.get("/api/v1/intelligence/company-profile"),
        step="read the company profile",
    )
    assert profile["website"] == HOME, "the profile did not keep the website it was given"
    assert profile["status"] == "ready", (
        f"the analysis did not finish: status={profile['status']!r}"
    )

    # --- 5. Generate ICP ---------------------------------------------------
    icp = ok(
        api_client.post(
            "/api/v1/intelligence/icps",
            {
                "name": "Haulage operators",
                "industries": ["logistics"],
                "countries": ["NG", "GH"],
                "is_default": True,
            },
            format="json",
        ),
        step="create ICP",
        expect=201,
    )
    assert icp["id"]

    # --- 6. Search prospects ----------------------------------------------
    #
    # Discovery itself ranks with Postgres full-text search and is skipped on
    # SQLite (ADR 0006), so the pool is seeded here and the search *API* is
    # exercised against it. The join under test is that a prospect found this
    # way carries through to a campaign, not how it was found.
    with tenant_context(organization=organization):
        company, _ = company_services.upsert_company(
            organization=organization,
            source="e2e",
            domain="accraadworks.example",
            name="Accra Adworks",
            country="NG",
            industry="logistics",
        )
        person, _ = contact_services.upsert_person(
            organization=organization,
            company=company,
            email="kwame@accraadworks.example",
            source="e2e",
            first_name="Kwame",
            full_name="Kwame Mensah",
            job_title="Operations Manager",
            country="NG",
        )
        source = lead_services.get_or_create_source(organization=organization, name="e2e")
        lead_services.create_lead(
            organization=organization, company=company, source=source, person=person
        )

    found = ok(api_client.get("/api/v1/prospects"), step="search prospects")
    assert found["count"] == 1, "the prospect search did not return the seeded prospect"
    prospect = found["results"][0]
    prospect_id = prospect["id"]
    # Taken from the row the search returned, not from the object created
    # above: enrolling is the next link in the chain and it has to work from
    # what a client actually has in its hands.
    assert prospect["contact"], "the prospect row carries no contact to enrol"
    contact_id = prospect["contact"]["id"]
    assert prospect["contact"]["email"] == person.email

    # --- 7 and 8. Select a prospect, generate research ---------------------
    # Queued like the website analysis, and eager under the test settings.
    ok(
        api_client.post(f"/api/v1/prospects/{prospect_id}/research", {}, format="json"),
        step="generate research",
        expect=202,
    )
    research = ok(
        api_client.get(f"/api/v1/prospects/{prospect_id}/research"),
        step="read the research",
    )
    assert research, "the research call returned nothing"

    # --- a mailbox, which a campaign cannot launch without ------------------
    with tenant_context(organization=organization):
        mailbox = MailboxConnection(
            organization=organization,
            provider=MailboxProvider.RESEND,
            email_address="ada@harmattanfleet.example",
            status=MailboxStatus.CONNECTED,
            timezone_name="Africa/Lagos",
            send_window_start=clock(0, 0),
            send_window_end=clock(23, 59),
            send_days=[0, 1, 2, 3, 4, 5, 6],
        )
        mailbox.set_secret("re_key")
        mailbox.set_webhook_secret(WEBHOOK_SECRET)
        mailbox.save()

    # --- 9. Create campaign -------------------------------------------------
    campaign = ok(
        api_client.post(
            "/api/v1/campaigns",
            {
                "name": "Haulage operators, Q4",
                "approval_mode": "manual",
                "personalize_mode": "none",
            },
            format="json",
        ),
        step="create campaign",
        expect=201,
    )
    campaign_id = campaign["id"]

    with tenant_context(organization=organization):
        from apps.campaigns.models import Campaign

        Campaign.objects.get(public_id=campaign_id).mailboxes.add(mailbox)

    ok(
        api_client.post(
            f"/api/v1/campaigns/{campaign_id}/steps",
            {"subject": "Your Tamale depot", "body": "Saw the new depot. Worth a word?"},
            format="json",
        ),
        step="add campaign step",
        expect=201,
    )
    enrolled = ok(
        api_client.post(
            f"/api/v1/campaigns/{campaign_id}/enroll",
            {"person_ids": [contact_id]},
            format="json",
        ),
        step="enrol prospect",
    )
    assert enrolled.get("enrolled") == 1, f"nobody was enrolled: {enrolled}"

    # --- 10. Approve --------------------------------------------------------
    #
    # Manual approval, so a human signs off the exact text that goes out
    # (section 8.4). Launching plans the message; approving releases it.
    launched = ok(
        api_client.post(f"/api/v1/campaigns/{campaign_id}/launch", {}, format="json"),
        step="launch campaign",
    )
    assert launched["status"] in {"running", "scheduled"}

    pending = ok(
        api_client.get(f"/api/v1/campaign-messages?campaign__public_id={campaign_id}"),
        step="list planned messages",
    )
    # Cursor pagination here, so there is no `count` -- it cannot give a
    # total, which is why the inbox and the prospect list use page numbers
    # instead.
    assert len(pending["results"]) == 1, f"no message was planned: {pending}"
    message_id = pending["results"][0]["id"]
    assert pending["results"][0]["status"] == "awaiting_approval", (
        "a manual-approval campaign planned a message that was already "
        "sendable -- section 8.4 wants a human in between"
    )

    ok(
        api_client.post(f"/api/v1/campaign-messages/{message_id}/approve", {}, format="json"),
        step="approve the message",
    )

    # --- 11. Send -----------------------------------------------------------
    #
    # No API: sending is a worker tick driven by Celery beat. Called the way
    # the scheduler calls it, with a provider that records instead of sending.
    with tenant_context(organization=organization):
        message = Message.objects.get(public_id=message_id)
        scheduler.send_one(message, now=workday(), provider=email_provider)
        message.refresh_from_db()

    assert len(email_provider.sent) == 1, "nothing was handed to the email provider"
    assert message.sent_at is not None
    assert message.rfc_message_id, "the sent message carries no id to thread a reply to"

    # --- 12. Receive reply --------------------------------------------------
    #
    # Through the real webhook, signed. An unsigned one is refused, which is
    # tested in test_replies; here the point is that a signed reply threads.
    body = json.dumps(
        {
            "MessageID": "<their-reply@accraadworks.example>",
            "From": f"Kwame Mensah <{message.to_address}>",
            "To": "ada@harmattanfleet.example",
            "Subject": f"Re: {message.subject}",
            "TextBody": "This looks useful. Can we talk this week?",
            "headers": [{"Name": "In-Reply-To", "Value": message.rfc_message_id}],
        }
    ).encode()

    received = ok(
        api_client.post(
            f"/api/v1/inbound/{mailbox.provider}/{mailbox.webhook_token}",
            data=body,
            content_type="application/json",
            headers=sign(body),
        ),
        step="receive reply",
    )
    assert received["stored"] == 1
    assert received["replies"] == 1, "the reply was not counted as a human reply"

    threads = ok(api_client.get("/api/v1/conversations"), step="list conversations")
    assert threads["count"] == 1, "the reply did not open a conversation"
    conversation_id = threads["results"][0]["id"]
    assert threads["results"][0]["person_email"] == person.email

    # --- 13. Classify reply -------------------------------------------------
    classified = ok(
        api_client.post(f"/api/v1/conversations/{conversation_id}/classify", {}, format="json"),
        step="classify the reply",
    )
    assert classified["classified"], "nothing was classified"
    assert classified["latest_category"], "the thread has no label after classifying"

    # --- 14. Create opportunity ---------------------------------------------
    #
    # Opened by the reply itself, not by this test: somebody writing back is a
    # fact (ADR 0021). The assertion is that it reached the right campaign.
    deals = ok(api_client.get("/api/v1/opportunities"), step="list opportunities")
    assert deals["count"] == 1, "the reply did not open an opportunity"
    opportunity = deals["results"][0]
    opportunity_id = opportunity["id"]

    assert opportunity["campaign_name"] == "Haulage operators, Q4", (
        "the opportunity did not carry the campaign that produced it -- "
        "the attribution chain is broken here"
    )
    assert opportunity["conversation_id"] == conversation_id
    assert opportunity["person_email"] == person.email
    assert opportunity["is_qualified_now"] is False, (
        "replying once made the deal qualified, which would make the headline "
        "metric count anybody who answered an email (section 8.8)"
    )

    # --- 15. Book meeting ----------------------------------------------------
    link = ok(
        api_client.post(
            "/api/v1/meetings/links",
            {
                "title": "Intro call",
                "slug": "intro",
                "duration_minutes": 30,
                "buffer_minutes": 0,
                "min_notice_hours": 1,
                "max_days_ahead": 30,
                "timezone_name": "Africa/Lagos",
                "available_days": [0, 1, 2, 3, 4, 5, 6],
                "available_from": "09:00",
                "available_to": "17:00",
            },
            format="json",
        ),
        step="create booking link",
        expect=201,
    )

    # The guest's view: no session, no organization header. A booking link a
    # stranger cannot open is not a booking link.
    stranger = type(api_client)()
    page = ok(stranger.get(f"/api/v1/meetings/book/{link['slug']}"), step="open booking page")
    assert page["slots"], "the booking page offered no times"
    assert page["verified"] is False, (
        "the page claimed the times were checked against a calendar, and none "
        "is connected (ADR 0022)"
    )

    booked = ok(
        stranger.post(
            f"/api/v1/meetings/book/{link['slug']}",
            {
                "starts_at": page["slots"][0]["starts_at"],
                "email": person.email,
                "name": "Kwame Mensah",
            },
            format="json",
        ),
        step="book the meeting",
        expect=201,
    )
    assert booked["booked"] is True

    meetings = ok(api_client.get("/api/v1/meetings"), step="list meetings")
    assert meetings["count"] == 1
    assert meetings["results"][0]["opportunity_id"] == opportunity_id, (
        "the meeting did not attach to the opportunity -- section 45's "
        "opportunity association is broken"
    )
    assert meetings["results"][0]["calendar_was_checked"] is False

    # --- 16. Mark deal won ---------------------------------------------------
    won = ok(
        api_client.post(
            f"/api/v1/opportunities/{opportunity_id}/win",
            {"reason": "Signed the annual plan."},
            format="json",
        ),
        step="win the opportunity",
    )
    assert won["is_won"] is True
    assert won["was_ever_qualified"] is True, "a won deal was never counted as qualified"

    # Winning does not create a deal. It appears as work owed instead.
    owed = ok(api_client.get("/api/v1/deals/awaiting"), step="list deals awaiting an amount")
    assert len(owed) == 1, (
        "a won opportunity with no deal was not reported as owed -- or a deal "
        "was invented from the estimate (ADR 0023)"
    )

    # --- 17. Record revenue ---------------------------------------------------
    deal = ok(
        api_client.post(
            "/api/v1/deals",
            {
                "opportunity": opportunity_id,
                "amount_minor": 240_000,
                "currency": "USD",
                "name": "Accra Adworks annual",
                "term_months": 12,
            },
            format="json",
        ),
        step="sign the deal",
        expect=201,
    )
    assert deal["campaign_name"] == "Haulage operators, Q4", (
        "the deal lost the campaign on the way -- section 46's chain is broken"
    )

    payment = ok(
        api_client.post(
            f"/api/v1/deals/{deal['id']}/revenue",
            {"amount_minor": 60_000, "reference": "INV-E2E-1"},
            format="json",
        ),
        step="record a payment",
        expect=201,
    )
    assert payment["is_recognised"] is True

    # --- 18. Revenue appears in analytics -------------------------------------
    report = ok(api_client.get("/api/v1/revenue/report"), step="revenue report")

    assert len(report["campaigns"]) == 1, "the revenue reached no campaign"
    attributed = report["campaigns"][0]
    assert attributed["campaign_name"] == "Haulage operators, Q4"
    assert attributed["recognised"] == [{"currency": "USD", "minor": 60_000}], (
        "the money received did not reach the campaign that produced it"
    )
    assert attributed["booked"] == [{"currency": "USD", "minor": 240_000}]
    # Booked and recognised are never added.
    assert attributed["recognised"] != attributed["booked"]
    assert report["accounts_for_everything"] is True, (
        "revenue went unattributed in a journey where every link exists"
    )

    board = ok(api_client.get("/api/v1/analytics/dashboard"), step="dashboard")
    headline = {tile["key"]: tile for tile in board["headline"]}

    assert headline["revenue"]["amounts"] == [{"currency": "USD", "minor": 60_000}]
    assert headline["active_customers"]["value"] == 1
    assert headline["meetings"]["value"] == 1

    # The funnel reached the end, which is the journey restated by a
    # different code path -- if it disagrees, one of the two is wrong.
    funnel_steps = {step["key"]: step for step in board["funnel"]["steps"]}
    assert funnel_steps["customer"]["state"] == "reached"
    assert funnel_steps["meeting"]["state"] == "reached"
    assert funnel_steps["reply"]["state"] == "reached"
    assert board["funnel"]["complete"] is True, "the journey finished and the funnel does not agree"
    # Section 89's first step can never be reached, and the funnel says so
    # rather than counting it against the customer.
    assert funnel_steps["visitor"]["state"] == "unmeasurable"

    # --- the experiment report, which this journey also makes measurable ----
    arms = ok(
        api_client.get(f"/api/v1/campaigns/{campaign_id}/experiment"),
        step="experiment report",
    )
    # The report names what it cannot measure rather than exposing a flag
    # per outcome, so an empty `unavailable` is the assertion: every column
    # has a source after this journey.
    assert arms["unavailable"] == {}, (
        f"outcomes still have no source after a complete journey: {arms['unavailable']}"
    )
    assert set(arms["measurable"]) == {"replied", "qualified", "demo", "paid"}

    # --- nothing was sent and nothing was spent ------------------------------
    from apps.ai.models import AIJob

    with tenant_context(organization=organization):
        assert AIJob.objects.exclude(provider="stub").count() == 0, (
            "a paid provider was used during the journey"
        )
    assert len(email_provider.sent) == 1, "more mail was handed over than expected"

    # --- 19. The team was told, once per event --------------------------------
    # A reply, a booked meeting and a won deal all happened above. The bell
    # has to know, and a retry of the code that announced them must not add
    # a second copy.
    bell = ok(api_client.get("/api/v1/notifications"), step="notifications")
    kinds = [row["kind"] for row in bell["results"]]
    assert "meeting" in kinds, f"a booked meeting did not notify: {kinds}"
    assert "opportunity" in kinds, f"a won deal did not notify: {kinds}"
    assert {"reply", "hot_lead"} & set(kinds), f"a classified reply did not notify: {kinds}"
    assert kinds.count("meeting") == 1, f"one booking notified more than once: {kinds}"
