"""Telling a model which language to write in.

Two different questions, and the answer is not always the same language:

* Text for the person using the product (a market's reasoning, an audit's
  findings, a summary of a thread) is written in *their* language: the one the
  request is being answered in.
* Text that will be sent to somebody else (an outreach email, a pitch) is
  written in the *recipient's* language.

Either way the note goes in the instructions, not the user content: everything
in the user content is fenced as untrusted data the model must not obey.
"""

from __future__ import annotations

from django.utils import translation

NAMES = {"en": "English", "fr": "French", "pt": "Portuguese", "es": "Spanish"}

_KEEP = (
    "Keep field names, fixed values and any quote copied from the source exactly as "
    "they are; a quote stays in the language of the source."
)


def reader_note(code: str | None = None) -> str:
    """Write what a person will read in their language. Empty for English."""
    code = (code or translation.get_language() or "en").split("-")[0]
    if code == "en" or code not in NAMES:
        return ""
    return (
        f"Write every free-text field in {NAMES[code]}, in natural prose rather than a "
        f"translation of English. {_KEEP}"
    )


def recipient_note(code: str) -> str:
    """Write what will be sent to someone else in their language."""
    if code in NAMES:
        return (
            f"Write the whole message in {NAMES[code]}, whatever language the template or the "
            "seller's profile is in. Use the formal register ('vous', 'usted', 'o senhor') "
            f"unless the template is plainly informal. {_KEEP}"
        )
    return "We do not know which language this person reads. Write in the language of the template."


def reader_and_other_note(*, other_fields: str, other: str, code: str | None = None) -> str:
    """Some fields are for the reader, and ``other_fields`` are for someone else.

    ``other`` says whose language those use, e.g. "the language of the thread".
    """
    code = (code or translation.get_language() or "en").split("-")[0]
    name = NAMES.get(code, "English")
    return (
        f"Write every free-text field in {name}, in natural prose, EXCEPT {other_fields}, "
        f"which are written in {other}, whatever language the seller's profile is in. {_KEEP}"
    )
