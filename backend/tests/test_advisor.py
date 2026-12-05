"""The growth advisor (PRD section 48).

What these defend.

**Findings come from rules over the customer's own numbers**, fire only above a
minimum sample, and say what they measured and which rule applied.

**Too little data is an answer.** Nothing is diagnosed from twelve messages.

**The model cannot make the report say something untrue.** It may cite only ids
it was given, and wording with a number that is not in the findings is discarded.

**It never fails for want of a model**, and an unchanged workspace is not billed
twice.
"""

from __future__ import annotations

from typing import Any

import pytest

from apps.advisor import agent, diagnose, playbook
from apps.advisor.models import AdvisorReport
from apps.ai.providers.stub import StubProvider
from apps.ai.schemas import AdvisorNote, GrowthAdvice
from apps.common.tenancy import unscoped


def facts(**over: Any) -> dict[str, Any]:
    base = {
        "icps": 1,
        "campaigns": 1,
        "prospects": 100,
        "prospects_with_email": 90,
        "companies": 100,
        "companies_with_signal": 40,
        "sent": 200,
        "bounced": 4,
        "replies": 12,
        "replies_classified": 12,
        "reply_categories": {},
        "positive_replies": 4,
        "declined_replies": 3,
        "hostile_replies": 1,
        "objections": 2,
        "meetings": 2,
        "meetings_held": 1,
        "meetings_no_show": 0,
        "opportunities": 2,
        "deals_won": 0,
        "customers": 0,
    }
    base.update(over)
    return base


def ids(result: dict[str, Any]) -> set[str]:
    return {f["id"] for f in result["findings"]}


# --------------------------------------------------------------------------- #
# Rules
# --------------------------------------------------------------------------- #


def test_a_healthy_looking_workspace_has_no_findings_and_does_not_claim_all_is_well():
    result = diagnose.diagnose(facts())
    assert result["mode"] == "performance" and result["findings"] == []
    summary = agent._summary("performance", [], result["insufficient"])
    assert "not the same as everything being fine" in summary


def test_before_anything_is_sent_it_reports_setup_not_performance():
    r = diagnose.diagnose(facts(sent=0, icps=0, prospects=0))
    assert r["mode"] == "setup" and ids(r) == {"no_icp", "no_prospects"}

    r = diagnose.diagnose(facts(sent=0))
    assert ids(r) == {"nothing_sent"}


@pytest.mark.parametrize(
    ("over", "expected"),
    [
        ({"bounced": 20}, "bounce_rate_high"),
        ({"replies": 1, "replies_classified": 1}, "low_reply_rate"),
        ({"declined_replies": 9}, "replies_say_wrong_audience"),
        ({"hostile_replies": 5}, "replies_hostile"),
        ({"positive_replies": 0}, "few_positive_replies"),
        ({"objections": 5}, "objections_dominate"),
        ({"positive_replies": 8, "opportunities": 1}, "positive_replies_not_followed_up"),
        ({"positive_replies": 8, "meetings": 0}, "interest_not_becoming_meetings"),
        ({"meetings_held": 3, "meetings_no_show": 4}, "high_no_show"),
        ({"meetings_held": 6, "meetings_no_show": 0, "meetings": 6}, "meetings_not_closing"),
        ({"prospects_with_email": 30}, "audience_unreachable"),
        ({"companies_with_signal": 5}, "few_buying_signals"),
    ],
)
def test_each_rule_fires_on_its_own_condition(over, expected):
    result = diagnose.diagnose(facts(**over))
    assert expected in ids(result), f"{expected} did not fire for {over}"
    finding = next(f for f in result["findings"] if f["id"] == expected)
    assert finding["rule"], "a finding must say which rule produced it"
    assert finding["facts"], "a finding must show the figures behind it"


def test_nothing_is_concluded_from_a_small_sample():
    r = diagnose.diagnose(
        facts(
            sent=12,
            bounced=6,
            replies=0,
            replies_classified=0,
            replies_hostile=0,
            positive_replies=0,
            meetings=0,
            meetings_held=0,
        )
    )
    assert "bounce_rate_high" not in ids(r) and "low_reply_rate" not in ids(r)
    areas = {i["area"] for i in r["insufficient"]}
    assert {"messaging", "replies", "qualification", "meetings"} <= areas
    messaging = next(i for i in r["insufficient"] if i["area"] == "messaging")
    assert (messaging["have"], messaging["need"]) == (12, diagnose.MIN_SENT)


def test_the_earliest_break_sorts_first_within_a_severity():
    r = diagnose.diagnose(facts(bounced=20, replies=0, replies_classified=0, positive_replies=0))
    high = [f for f in r["findings"] if f["severity"] == "high"]
    assert [f["area"] for f in high] == ["deliverability", "messaging"]


def test_it_says_what_it_does_not_look_at():
    areas = {n["area"] for n in diagnose.diagnose(facts())["not_assessed"]}
    assert {"website", "pricing", "your market"} <= areas


def test_every_finding_has_playbook_advice():
    every = {
        "no_icp",
        "no_prospects",
        "nothing_sent",
        "audience_unreachable",
        "few_buying_signals",
        "bounce_rate_high",
        "low_reply_rate",
        "replies_say_wrong_audience",
        "replies_hostile",
        "few_positive_replies",
        "objections_dominate",
        "positive_replies_not_followed_up",
        "interest_not_becoming_meetings",
        "high_no_show",
        "meetings_not_closing",
    }
    for finding_id in every:
        assert finding_id in playbook.PLAYBOOK, finding_id
        assert playbook.PLAYBOOK[finding_id]["action"]


def test_impact_is_arithmetic_on_their_numbers_or_nothing():
    f = facts(sent=300, bounced=30)
    assert playbook.impact("low_reply_rate", f)["text"].startswith("At 300 messages")
    assert "not a prediction" in playbook.impact("low_reply_rate", f)["text"]
    assert playbook.impact("bounce_rate_high", f) == {
        "kind": "arithmetic",
        "text": "30 sends were lost to bounces.",
    }
    assert playbook.impact("meetings_not_closing", f) == {"kind": "none", "text": "Not estimated."}


# --------------------------------------------------------------------------- #
# The model's part
# --------------------------------------------------------------------------- #


@pytest.fixture
def broken(monkeypatch):
    from apps.advisor import evidence

    monkeypatch.setattr(
        evidence,
        "gather",
        lambda *, organization: facts(bounced=20, replies=1, replies_classified=1),
    )


@pytest.mark.django_db
def test_without_a_model_the_report_is_still_complete(organization, broken):
    report, saved = agent.ask(organization=organization, provider=StubProvider())
    assert saved is False
    assert report.recommendations and all(
        r["worded_by"] == "playbook" for r in report.recommendations
    )
    assert report.summary.startswith("The earliest problem we can see")
    assert report.mode == "performance" and report.findings


@pytest.mark.django_db
def test_good_model_wording_is_used(organization, broken):
    provider = StubProvider(
        responses=[
            GrowthAdvice(
                summary="Bounces come first: 20 of 200 messages bounced, so fix the list.",
                priority=["low_reply_rate", "bounce_rate_high"],
                notes=[
                    AdvisorNote(
                        finding_id="bounce_rate_high", advice="Clean the 20 bounced addresses out."
                    )
                ],
            )
        ]
    )
    report, _ = agent.ask(organization=organization, provider=provider)
    assert report.ai_used is True and report.prompt_pin
    assert report.summary.startswith("Bounces come first")
    by_id = {r["finding_id"]: r for r in report.recommendations}
    assert by_id["bounce_rate_high"]["action"] == "Clean the 20 bounced addresses out."
    assert by_id["bounce_rate_high"]["worded_by"] == "ai"
    assert by_id["low_reply_rate"]["worded_by"] == "playbook"
    assert report.recommendations[0]["finding_id"] == "low_reply_rate"


@pytest.mark.django_db
def test_invented_numbers_and_ids_are_thrown_away(organization, broken):
    provider = StubProvider(
        responses=[
            GrowthAdvice(
                summary="Industry average reply rate is 4.2%, you are far below.",
                priority=["made_up_finding"],
                notes=[
                    AdvisorNote(
                        finding_id="bounce_rate_high", advice="You will gain 35% more replies."
                    ),
                    AdvisorNote(finding_id="not_a_finding", advice="Do something."),
                ],
            )
        ]
    )
    report, _ = agent.ask(organization=organization, provider=provider)
    assert report.ai_used is False
    assert "4.2" not in report.summary and report.summary.startswith("The earliest problem")
    assert all(r["worded_by"] == "playbook" for r in report.recommendations)
    assert "discarded" in report.ai_note
    assert "35" not in str(report.recommendations)


@pytest.mark.django_db
def test_a_failing_model_does_not_fail_the_report(organization, broken):
    from apps.ai.providers.stub import ExplodingProvider

    report, _ = agent.ask(organization=organization, provider=ExplodingProvider())
    assert report.recommendations and report.ai_used is False
    assert "failed" in report.ai_note


@pytest.mark.django_db
def test_an_exhausted_budget_degrades_to_the_standard_advice(organization, broken, monkeypatch):
    from apps.billing.spend import SpendCapReached, Verdict

    def refuse(**kwargs):
        raise SpendCapReached(
            Verdict(allowed=False, message="The AI budget is spent until the 1st.")
        )

    monkeypatch.setattr(agent, "run_prompt", refuse)
    report, _ = agent.ask(organization=organization)
    assert report.recommendations and report.ai_used is False
    assert "budget" in report.ai_note


@pytest.mark.django_db
def test_setup_mode_and_clean_workspaces_cost_nothing(organization, monkeypatch):
    from apps.advisor import evidence

    def forbidden(**kwargs):
        raise AssertionError("a model was called when there was nothing to reword")

    monkeypatch.setattr(agent, "run_prompt", forbidden)
    monkeypatch.setattr(
        evidence, "gather", lambda *, organization: facts(sent=0, prospects=0, icps=0)
    )
    assert agent.ask(organization=organization)[0].mode == "setup"
    monkeypatch.setattr(evidence, "gather", lambda *, organization: facts())
    assert agent.ask(organization=organization, refresh=True)[0].findings == []


@pytest.mark.django_db
def test_asking_again_with_nothing_changed_returns_the_saved_report(organization, broken):
    first, saved = agent.ask(organization=organization, provider=StubProvider())
    second, saved_again = agent.ask(organization=organization, provider=StubProvider())
    assert saved is False and saved_again is True and first.pk == second.pk

    third, _ = agent.ask(organization=organization, refresh=True, provider=StubProvider())
    assert third.pk != first.pk


@pytest.mark.django_db
def test_changed_numbers_make_a_new_report(organization, monkeypatch):
    from apps.advisor import evidence

    monkeypatch.setattr(evidence, "gather", lambda *, organization: facts(bounced=20))
    a, _ = agent.ask(organization=organization, provider=StubProvider())
    monkeypatch.setattr(evidence, "gather", lambda *, organization: facts(bounced=21))
    b, saved = agent.ask(organization=organization, provider=StubProvider())
    assert saved is False and a.pk != b.pk


# --------------------------------------------------------------------------- #
# Real counting
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
def test_evidence_counts_an_empty_workspace_as_zeros_and_diagnoses_setup(organization):
    from apps.advisor import evidence

    counted = evidence.gather(organization=organization)
    assert counted["prospects"] == 0 and counted["sent"] == 0
    assert diagnose.diagnose(counted)["mode"] == "setup"


@pytest.mark.django_db
def test_evidence_is_this_workspaces_alone(organization, other_organization):
    from apps.advisor import evidence
    from apps.companies import services as company_services
    from apps.contacts import services as contact_services
    from apps.leads import services as lead_services

    with unscoped():
        company, _ = company_services.upsert_company(
            organization=other_organization, source="t", domain="rival.example", name="Rival"
        )
        person, _ = contact_services.upsert_person(
            organization=other_organization, company=company, email="x@rival.example", source="t"
        )
        source = lead_services.get_or_create_source(organization=other_organization, name="t")
        lead_services.create_lead(
            organization=other_organization, company=company, source=source, person=person
        )
    assert evidence.gather(organization=other_organization)["prospects"] == 1
    assert evidence.gather(organization=organization)["prospects"] == 0


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
def test_the_api_reads_nothing_until_asked_then_serves_the_saved_report(
    organization, other_organization, owner, auth_client, make_member, monkeypatch
):
    from apps.advisor import evidence
    from apps.organizations.models import Membership
    from apps.organizations.roles import Role

    monkeypatch.setattr(evidence, "gather", lambda *, organization: facts(bounced=20))
    client = auth_client(owner, organization)
    assert client.get("/api/v1/advisor/report").json() == {"report": None}

    first = client.post("/api/v1/advisor/report", {}, format="json").json()["report"]
    assert first["saved_copy"] is False and first["findings"]
    assert {"summary", "recommendations", "insufficient", "not_assessed", "facts"} <= set(first)

    again = client.post("/api/v1/advisor/report", {}, format="json").json()["report"]
    assert again["saved_copy"] is True and again["id"] == first["id"]
    assert client.get("/api/v1/advisor/report").json()["report"]["id"] == first["id"]

    # Another workspace sees none of it.
    with unscoped():
        rival = Membership.all_objects.get(organization=other_organization, role=Role.OWNER).user
    assert auth_client(rival, other_organization).get("/api/v1/advisor/report").json() == {
        "report": None
    }

    # A viewer may read the saved report but cannot start a new one, which spends AI budget.
    viewer = make_member(organization, Role.VIEWER).user
    assert auth_client(viewer, organization).get("/api/v1/advisor/report").status_code == 200
    assert (
        auth_client(viewer, organization)
        .post("/api/v1/advisor/report", {}, format="json")
        .status_code
        == 403
    )
    with unscoped():
        assert AdvisorReport.all_objects.filter(organization=organization).count() == 1
