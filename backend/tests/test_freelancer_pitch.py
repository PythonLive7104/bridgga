"""Replying to a job post as a freelancer.

The pitch is sent under a real person's name, so these tests are about what it
is not allowed to say: a result they never wrote, years of experience nobody
counted, a figure from nowhere. Each is a thing a model asked to win a job
reaches for, and each rejects the whole draft.
"""

from __future__ import annotations

from typing import Any

import pytest

from apps.ai.providers.stub import ExplodingProvider, StubProvider
from apps.ai.schemas import PitchDraft, PitchFit
from apps.campaigns import pitch
from apps.common.tenancy import tenant_context
from apps.intelligence import agents

pytestmark = pytest.mark.django_db

URL = "/api/v1/freelancer/pitch"

POST = (
    "We are a small fintech looking for a Django developer to build an invoice "
    "parsing API. It needs to handle PDF uploads and return structured data. "
    "Budget is flexible for the right person."
)
PROOF = "Cut an invoice parser's runtime from 40s to 6s"


@pytest.fixture
def freelancer(organization: Any) -> Any:
    profile = agents.get_or_create_profile(organization=organization)
    with tenant_context(organization=organization):
        profile.seller_kind = "freelancer"
        profile.freelancer_services = ["Django development", "API integrations"]
        profile.freelancer_proof = [{"result": PROOF, "link": ""}]
        profile.save()
    return profile


def a_draft(**overrides: Any) -> PitchDraft:
    defaults: dict[str, Any] = {
        "fit": PitchFit.STRONG,
        "fit_reason": "They want Django and an API, which are both listed services.",
        "subject": "Your invoice parsing API",
        "message": (
            "You are after a Django developer for an invoice parsing API that takes "
            "PDF uploads. I build exactly that kind of API. "
            f"{PROOF}. Could we talk through the PDF formats you expect?"
        ),
        "from_the_post": ["invoice parsing API", "PDF uploads"],
        "proof_used": [PROOF],
        "questions": ["What is the budget range?"],
    }
    return PitchDraft(**(defaults | overrides))


def run(organization: Any, draft: PitchDraft) -> pitch.Pitched:
    return pitch.draft_pitch(
        organization=organization, post=POST, provider=StubProvider(responses=[draft])
    )


def test_a_careful_pitch_is_accepted(organization: Any, freelancer: Any) -> None:
    result = run(organization, a_draft())

    assert not result.refused, result.refused
    assert PROOF in result.pitch.message


def test_a_result_the_freelancer_never_wrote_is_refused(organization: Any, freelancer: Any) -> None:
    """The failure that ends a freelancer's reputation."""
    result = run(
        organization,
        a_draft(
            message="I rebuilt a bank's onboarding flow. Could we talk?",
            proof_used=["Rebuilt a bank's onboarding flow"],
        ),
    )

    assert "did not write" in result.refused
    assert result.pitch.message == ""


def test_invented_experience_is_refused(organization: Any, freelancer: Any) -> None:
    result = run(
        organization,
        a_draft(message="With 8 years of experience building APIs I can help. Shall we talk?"),
    )

    assert "8 years" in result.refused


def test_a_figure_from_nowhere_is_refused(organization: Any, freelancer: Any) -> None:
    result = run(
        organization,
        a_draft(message="I can deliver this for $2,500 in two weeks. Shall we talk?"),
    )

    assert "figure" in result.refused


def test_a_quote_that_is_not_in_the_post_is_refused(organization: Any, freelancer: Any) -> None:
    result = run(organization, a_draft(from_the_post=["a blockchain wallet"]))

    assert "not in the post" in result.refused


def test_a_specific_time_and_an_attachment_are_refused(organization: Any, freelancer: Any) -> None:
    result = run(
        organization,
        a_draft(message="I have attached my CV. Can we speak on Tuesday?", proof_used=[]),
    )

    assert "attached" in result.refused
    assert "time" in result.refused


def test_a_weak_fit_returns_no_message(organization: Any, freelancer: Any) -> None:
    result = run(
        organization,
        a_draft(
            fit=PitchFit.WEAK,
            fit_reason="They want a logo designer.",
            message="Happy to help with your logo!",
            subject="Logo",
            proof_used=[],
            from_the_post=[],
        ),
    )

    assert result.pitch.fit == PitchFit.WEAK
    assert result.pitch.message == ""


def test_a_company_cannot_use_it(organization: Any) -> None:
    agents.get_or_create_profile(organization=organization)

    result = pitch.draft_pitch(organization=organization, post=POST, provider=ExplodingProvider())

    assert result.pitch is None
    assert "freelancer" in result.problems[0]


def test_it_will_not_spend_money_on_a_short_post(organization: Any, freelancer: Any) -> None:
    result = pitch.draft_pitch(
        organization=organization, post="need dev", provider=ExplodingProvider()
    )

    assert result.pitch is None


def test_a_model_failure_is_reported_not_raised(organization: Any, freelancer: Any) -> None:
    result = pitch.draft_pitch(organization=organization, post=POST, provider=ExplodingProvider())

    assert result.pitch is None
    assert "could not be written" in result.problems[0]


def test_the_endpoint_returns_the_draft(
    organization: Any, owner: Any, freelancer: Any, auth_client: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr("apps.ai.runner.get_provider", lambda: StubProvider(responses=[a_draft()]))

    response = auth_client(owner, organization).post(URL, {"post": POST}, format="json")

    assert response.status_code == 200, response.content
    assert response.json()["pitch"]["fit"] == "strong"
    assert response.json()["refused"] == ""


def test_the_endpoint_explains_a_refusal_to_start(
    organization: Any, owner: Any, auth_client: Any
) -> None:
    response = auth_client(owner, organization).post(URL, {"post": POST}, format="json")

    assert response.status_code == 400


def test_a_viewer_cannot_spend_money_on_it(
    organization: Any, freelancer: Any, make_member: Any, auth_client: Any
) -> None:
    from apps.organizations.roles import Role

    member = make_member(organization=organization, role=Role.VIEWER)

    assert auth_client(member.user, organization).post(URL, {"post": POST}).status_code == 403


def test_there_is_no_endpoint_that_sends_a_pitch(
    organization: Any, owner: Any, freelancer: Any, auth_client: Any
) -> None:
    client = auth_client(owner, organization)

    for path in ("send", "pitch/send", "freelancer/send"):
        assert client.post(f"/api/v1/freelancer/{path}").status_code == 404


def test_a_result_cited_with_its_link_is_still_the_freelancers_own(
    organization: Any, freelancer: Any
) -> None:
    """Found on the first live run: the context lists "text (link)" and the model
    copied it back that way, so a correctly cited result was refused as an
    invention every time. The link is the freelancer's own; the words are what
    must match."""
    with tenant_context(organization=organization):
        freelancer.freelancer_proof = [{"result": PROOF, "link": "https://x.example/case"}]
        freelancer.save()

    result = run(organization, a_draft(proof_used=[f"{PROOF} (https://x.example/case)"]))

    assert not result.refused, result.refused


def test_a_link_does_not_launder_a_different_result(organization: Any, freelancer: Any) -> None:
    result = run(
        organization,
        a_draft(proof_used=["Rebuilt a bank's onboarding (https://x.example/case)"]),
    )

    assert "did not write" in result.refused
