"""Reading an inbound email (PRD sections 42, 63).

Two jobs, both of which exist because the obvious version is wrong.

## Stripping the quote

An email client includes the message being answered. So an inbound reply
contains our own text, which contains our own footer, which contains the
words "To stop receiving these". A keyword check for an opt-out against the
*whole* body therefore matches every reply we ever get -- and would suppress
somebody for answering "sure, happy to talk".

``new_text`` is what this person wrote this time. Everything downstream reads
it rather than the body: the opt-out check, the classification agent in 4.1,
and the inbox preview.

Erring is cheap in one direction and not the other. Keeping too much quoted
text risks a false opt-out, which silently loses a prospect. Removing a line
of real text costs a slightly short preview. So the markers here are the
unambiguous ones, and anything uncertain is kept -- except where keeping it
would reach the opt-out check, which is why that check runs on the first
paragraph rather than on everything above the quote.

## Spotting a machine

An out-of-office is not a human answering. Treated as a reply it stops a
sequence for somebody's holiday and files a non-answer in the inbox as work
to do. RFC 3834 exists for exactly this and defines ``Auto-Submitted``, so the
headers are checked first and the body only as a fallback -- a human can
write "I am out of the office next week" in a genuine reply, and a header
cannot be written by accident.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Lines that begin quoted history, in the forms the common clients produce.
#: Anchored at the start of a line and deliberately narrow: a loose pattern
#: eats real text, and the cost of keeping a quote is smaller than the cost of
#: losing the reply.
QUOTE_MARKERS = (
    # "On Mon, 12 Oct 2026 at 09:00, Ada <ada@x> wrote:"
    re.compile(r"^\s*On .{6,120}\bwrote:\s*$", re.IGNORECASE),
    # Outlook and many webmail clients.
    re.compile(r"^\s*-{2,}\s*Original Message\s*-{2,}\s*$", re.IGNORECASE),
    re.compile(r"^\s*_{5,}\s*$"),
    re.compile(r"^\s*From:\s*.+@.+$", re.IGNORECASE),
    re.compile(r"^\s*Sent from my \w+", re.IGNORECASE),
    # Our own footer, which is the one that would otherwise be read as an
    # opt-out request on every single reply.
    re.compile(r"^\s*To stop receiving these:", re.IGNORECASE),
    re.compile(r"^\s*Sent by .{1,80}\.\s*$"),
)

#: A line of only ``---`` or ``--`` starts a signature by long convention.
SIGNATURE_MARKER = re.compile(r"^\s*-{2,3}\s*$")

#: Headers that say a machine sent this. RFC 3834 for the first; the others
#: are what the field actually uses.
AUTO_HEADERS: dict[str, tuple[str, ...]] = {
    "auto-submitted": ("auto-replied", "auto-generated", "auto-notified"),
    "x-autoreply": ("yes", "true"),
    "x-autorespond": (),
    "x-auto-response-suppress": (),
    "precedence": ("auto_reply", "bulk", "junk", "list"),
    "x-mailer": ("microsoft exchange server",),
}

#: Subject prefixes that mean a machine, in the languages the launch markets
#: use. Checked only when a header has not already settled it.
AUTO_SUBJECTS = (
    "out of office",
    "out of the office",
    "automatic reply",
    "auto-reply",
    "autoreply",
    "away from my",
    "on annual leave",
    "absence",
    "absent du bureau",
    "reponse automatique",
    "réponse automatique",
    "undelivered mail returned to sender",
    "mail delivery failed",
    "delivery status notification",
    "returned mail",
)

#: Unmistakable requests to be removed. Narrow on purpose: section 63 requires
#: honouring an opt-out, and a loose list would suppress people who wrote
#: "please stop sending me the weekly one, the monthly is fine".
OPT_OUT_PHRASES = (
    "unsubscribe",
    "remove me",
    "take me off",
    "opt out",
    "opt-out",
    "stop emailing",
    "stop contacting",
    "do not contact",
    "don't contact me",
    "do not email",
    "don't email me",
    "no longer wish to receive",
    "delete my data",
    "désabonner",
    "desabonner",
    "retirez-moi",
)

#: A bounce arriving as an email rather than through a webhook. Treated as a
#: machine message and never as a reply.
BOUNCE_SENDERS = (
    "mailer-daemon",
    "postmaster",
    "no-reply",
    "noreply",
    "do-not-reply",
    "donotreply",
)


@dataclass(slots=True)
class Machine:
    """Whether a message was generated, and what kind."""

    is_machine: bool
    kind: str = ""
    why: str = ""


def strip_quote(body: str) -> str:
    """The part of a reply the sender wrote this time.

    Cuts at the first unambiguous quote marker, then at a signature line.
    Returns the whole body when nothing matches, which is the safe direction:
    a reply with no detectable quote is usually a short reply with no quote.
    """
    text = (body or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")

    cut = len(lines)
    for index, line in enumerate(lines):
        if any(marker.match(line) for marker in QUOTE_MARKERS):
            cut = index
            break
        # A run of quoted lines. One ">" line can be a quote inside a genuine
        # reply, so two consecutive ones are required before cutting.
        if line.startswith(">") and index + 1 < len(lines) and lines[index + 1].startswith(">"):
            cut = index
            break

    kept = lines[:cut]

    for index, line in enumerate(kept):
        if SIGNATURE_MARKER.match(line):
            kept = kept[:index]
            break

    return "\n".join(kept).strip()


def first_paragraph(text: str) -> str:
    """The opening of what somebody wrote.

    The opt-out check runs on this rather than on everything above the quote,
    because a client this parser does not recognise leaves the quote in --
    and the quote contains our footer. Somebody asking to be removed does so
    at the start, not after three paragraphs of our own text.
    """
    stripped = (text or "").strip()
    if not stripped:
        return ""
    for block in re.split(r"\n\s*\n", stripped):
        if block.strip():
            return block.strip()
    return stripped


def detect_machine(
    *, headers: dict[str, str], subject: str = "", from_address: str = ""
) -> Machine:
    """Whether a machine sent this.

    Headers first, because a human can genuinely write "I am out of the
    office next week" in a real reply and a header cannot be written by
    accident. The subject and the sender are fallbacks for the systems that
    do not set one.
    """
    lowered = {key.lower(): (value or "") for key, value in (headers or {}).items()}

    for header, values in AUTO_HEADERS.items():
        raw = lowered.get(header, "").strip().lower()
        if not raw:
            continue
        if not values or any(value in raw for value in values):
            return Machine(True, kind="auto_submitted", why=f"{header}: {raw}"[:200])

    # A list header means we are talking to a mailing list, not a buyer.
    if lowered.get("list-id") or lowered.get("list-unsubscribe"):
        return Machine(True, kind="mailing_list", why="carries list headers")

    subject_lower = (subject or "").strip().lower()
    for phrase in AUTO_SUBJECTS:
        if phrase in subject_lower:
            kind = "bounce" if "deliver" in phrase or "returned" in phrase else "out_of_office"
            return Machine(True, kind=kind, why=f"subject: {phrase}")

    local = (from_address or "").split("@", 1)[0].lower()
    for sender in BOUNCE_SENDERS:
        if sender in local:
            return Machine(True, kind="system_sender", why=f"from: {local}")

    return Machine(False)


def detect_opt_out(new_text: str) -> str:
    """The opt-out phrase somebody used, or an empty string.

    Run on ``new_text`` and in practice on its first paragraph, for the reason
    in the module docstring: our own footer says "To stop receiving these",
    and checking the whole body would read every reply as a request to be
    removed.
    """
    opening = first_paragraph(new_text).lower()
    if not opening:
        return ""
    for phrase in OPT_OUT_PHRASES:
        if phrase in opening:
            return phrase
    return ""


def normalise_subject(subject: str) -> str:
    """A subject with the reply and forward prefixes removed.

    Used only by the weaker threading strategies. Handles the prefixes the
    launch markets' clients produce, including the French ones, and the
    stacked form ("Re: Re: Fwd:") that a long thread accumulates.
    """
    text = (subject or "").strip()
    pattern = re.compile(r"^\s*(re|fw|fwd|aw|rép|rep|ref|tr)\s*(\[\d+\])?\s*:\s*", re.IGNORECASE)
    while True:
        shorter = pattern.sub("", text, count=1)
        if shorter == text:
            break
        text = shorter
    return re.sub(r"\s+", " ", text).strip().lower()


def parse_message_ids(value: str) -> list[str]:
    """The Message-IDs in an ``In-Reply-To`` or ``References`` header.

    Both are space-separated lists of angle-bracketed ids, and clients are
    inconsistent about whitespace and about how many they include.
    """
    return re.findall(r"<[^<>\s]+>", value or "")


__all__ = [
    "AUTO_HEADERS",
    "AUTO_SUBJECTS",
    "BOUNCE_SENDERS",
    "OPT_OUT_PHRASES",
    "QUOTE_MARKERS",
    "Machine",
    "detect_machine",
    "detect_opt_out",
    "first_paragraph",
    "normalise_subject",
    "parse_message_ids",
    "strip_quote",
]
