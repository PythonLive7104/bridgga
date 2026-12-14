"""Pitching a job post (freelancer setup).

A freelancer pastes a post -- a job on a board, a founder asking for help on a
forum, an agency's call for contractors -- and gets a draft reply written from
their own details.

## What it is not allowed to say

The pitch is written *as* the freelancer and sent under their name, so its
worst failure is a claim they cannot back up: a result they never delivered,
"five years of experience" nobody counted, a client they never had. A model
asked to win a job reaches for all three. So the draft is checked in code and
rejected whole, never edited:

* every result it cites must be, word for word, one the freelancer wrote;
* every phrase it says it answered must really be in the post;
* any figure must already be in the post or in the freelancer's own details;
* any "N years", "many clients" or "several projects" must already be there;
* no specific meeting time, no "attached", no price or guarantee.

Rejected rather than repaired, for the reason ``briefing`` gives: a pitch with
its lie deleted is a pitch nobody wrote.

## Nothing here sends

The result is text for the freelancer to read, change and send themselves.
Nothing is stored: it is one paid model call returned to a screen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import structlog

from apps.ai import language as ai_language
from apps.ai.runner import run_prompt
from apps.ai.schemas import PitchDraft, PitchFit
from apps.campaigns.personalization import FALSE_FAMILIARITY, TELLS
from apps.messaging.briefing import FALSE_CLAIMS, NUMERIC_CLAIM, TIME_COMMITMENT

logger = structlog.get_logger(__name__)

MIN_POST = 40
MAX_POST = 8_000

#: The claims about oneself that a pitch makes without a figure. Only the
#: freelancer can say how long they have worked or for how many people.
EXPERIENCE_CLAIM = re.compile(
    r"\b(?:\d+\+?|several|many|dozens of|hundreds of|numerous)\s+"
    r"(?:years?|clients?|projects?|companies|startups|businesses)\b",
    re.IGNORECASE,
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().lower()


#: A result is listed to the model as "text (link)". Models copy it that way, so
#: a citation arrives as "text (https://...)". The link is the freelancer's own
#: and is not a claim, so it is set aside before comparing the words.
TRAILING_LINK = re.compile(r"\s*\(\s*https?://[^)\s]+\s*\)\s*$", re.IGNORECASE)


def _cited_text(text: str) -> str:
    return _norm(TRAILING_LINK.sub("", text or ""))


@dataclass
class Pitched:
    pitch: PitchDraft | None = None
    refused: str = ""
    problems: list[str] = field(default_factory=list)


def verify_pitch(draft: PitchDraft, *, post: str, seller: str, proof: list[str]) -> list[str]:
    """What is wrong with this draft. Empty means it may be shown."""
    message = (draft.message or "").strip()
    if not message:
        return []  # a weak fit with no message is a valid answer

    problems: list[str] = []
    haystack = _norm(f"{post}\n{seller}")
    lowered = _norm(message)
    own_results = [_norm(item) for item in proof]

    for cited in draft.proof_used:
        if _cited_text(cited) not in own_results:
            problems.append("Cites a result the freelancer did not write.")
            break

    for phrase in draft.from_the_post:
        if _norm(phrase) not in _norm(post):
            problems.append(f"Quotes '{phrase[:40]}', which is not in the post.")
            break

    for found in NUMERIC_CLAIM.findall(message):
        if _norm(found) not in haystack:
            problems.append(f"'{found.strip()}' is a figure that is not in the post.")

    for found in EXPERIENCE_CLAIM.findall(message):
        if _norm(found) not in haystack:
            problems.append(f"Claims '{found}', which the freelancer never said.")

    found_time = TIME_COMMITMENT.search(message)
    if found_time and _norm(found_time.group(0)) not in haystack:
        problems.append(f"Offers a specific time: '{found_time.group(0)}'.")

    for phrase in FALSE_CLAIMS:
        if phrase in lowered:
            problems.append(f"Promises something nobody authorised: '{phrase}'.")

    for phrase in FALSE_FAMILIARITY + TELLS:
        if phrase in lowered:
            problems.append(f"Contains '{phrase}'.")

    return problems


def draft_pitch(*, organization: Any, post: str, provider: Any = None) -> Pitched:
    """Draft a reply to ``post``. Never raises: the caller is a screen."""
    from apps.common.tenancy import tenant_context
    from apps.intelligence.models import active_profile
    from apps.intelligence.research_agents import build_seller_context
    from apps.intelligence.seller import is_freelancer

    text = (post or "").strip()
    if len(text) < MIN_POST:
        return Pitched(problems=["Paste the whole post. That one is too short to answer."])
    if len(text) > MAX_POST:
        return Pitched(problems=[f"That post is longer than {MAX_POST:,} characters."])

    with tenant_context(organization=organization):
        profile = active_profile(organization)
    if profile is None or not is_freelancer(profile):
        return Pitched(
            problems=["Set up who is selling first: choose 'A freelancer' on Your company."]
        )
    if not profile.freelancer_services:
        return Pitched(problems=["Add the services you offer on Your company first."])

    seller = build_seller_context(organization=organization)
    proof = [str(e["result"]) for e in (profile.freelancer_proof or []) if e.get("result")]

    try:
        result = run_prompt(
            organization=organization,
            prompt="freelancer_pitch",
            user_content=f"THE POST\n{text}",
            cacheable_context=seller,
            feature="freelancer_pitch",
            language_note=ai_language.reader_and_other_note(
                other_fields="`subject` and `message`", other="the language of the post"
            ),
            provider=provider,
        )
    except Exception as exc:
        logger.warning(
            "freelancer_pitch_failed",
            organization_id=str(organization.public_id),
            error=str(exc)[:200],
        )
        return Pitched(problems=[f"The pitch could not be written: {str(exc)[:180]}"])

    draft: PitchDraft = result.output
    problems = verify_pitch(draft, post=text, seller=seller, proof=proof)
    if problems:
        logger.info(
            "freelancer_pitch_rejected",
            organization_id=str(organization.public_id),
            problems=problems[:3],
        )
        # Keep the fit, which is useful on its own; drop the message.
        draft = draft.model_copy(update={"message": "", "subject": "", "proof_used": []})
        return Pitched(pitch=draft, refused=" ".join(problems)[:400])

    if draft.fit == PitchFit.WEAK:
        draft = draft.model_copy(update={"message": "", "subject": ""})
    return Pitched(pitch=draft)
