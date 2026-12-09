"""Who is selling: a company, or one freelancer (PRD section 26).

A freelancer's site describes one person offering a service, and the company
profile reads it as a business. That is mostly fine, but three things only the
freelancer knows decide who they should write to and what they can claim:
which services they sell, what they charge, and what they have actually done
for people. They are written by the freelancer here and are **never** produced
or filled in by a model -- proof especially, because a cold email that cites a
result the sender never delivered is the one thing that ends a freelancer's
reputation.

This module turns them into the text the other agents already read, so the ICP,
the market ranking, prospect research and campaign messages all see them
without each knowing the seller is a freelancer.
"""

from __future__ import annotations

from typing import Any

FREELANCER = "freelancer"

#: Said to every agent once, in one place. It stops a model from reading a
#: one-person service as a company with staff and "enterprise buyers".
FREELANCER_NOTE = (
    "The seller is ONE FREELANCER selling their own time and skill, not a company "
    "with a team. Suggest buyers who hire freelancers for this kind of work -- "
    "small and mid-sized businesses, agencies short on capacity, startups, "
    "founders -- and do not target large enterprises that buy only from vendors. "
    "Messages are written in the first person, from the freelancer."
)

MAX_SERVICES = 10
MAX_PROOF = 8


def is_freelancer(profile: Any) -> bool:
    return bool(profile) and getattr(profile, "seller_kind", "") == FREELANCER


def freelancer_lines(profile: Any) -> list[str]:
    """The freelancer's own facts as prompt lines. Empty for a company."""
    if not is_freelancer(profile):
        return []

    lines = [FREELANCER_NOTE]
    if profile.freelancer_services:
        lines.append("Services offered: " + ", ".join(profile.freelancer_services))
    if profile.freelancer_rate_note:
        lines.append(f"Rates, in the freelancer's words: {profile.freelancer_rate_note}")
    if profile.freelancer_availability:
        lines.append(f"Availability: {profile.freelancer_availability}")

    proof = [
        entry
        for entry in (profile.freelancer_proof or [])
        if isinstance(entry, dict) and entry.get("result")
    ]
    if proof:
        lines.append(
            "Past results the freelancer supplied. These are the ONLY proof that may be "
            "cited, and only as written -- never add, round up or rephrase a figure:"
        )
        for entry in proof:
            link = f" ({entry['link']})" if entry.get("link") else ""
            lines.append(f"- {entry['result']}{link}")
    else:
        lines.append(
            "The freelancer has supplied no past results. Do not claim any, and do not "
            "imply experience with a named client or industry."
        )
    return lines
