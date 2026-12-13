"""The default pipeline's words, in the reader's language.

Stage and pipeline names are the customer's: they are stored, editable, and
nothing in the product matches on them. The nine defaults are seeded in English
whatever language the workspace was created in, though, and showing "Contacted"
to someone reading French is the one place a customer sees English they never
wrote.

So a name or description that is still *exactly* the seeded English text is
shown translated, and anything the customer has changed is shown as they wrote
it. Nothing is rewritten in the database.
"""

from __future__ import annotations

from django.utils.translation import gettext_lazy as _

STAGE_NAMES = {
    "New": _("New"),
    "Contacted": _("Contacted"),
    "Engaged": _("Engaged"),
    "Qualified": _("Qualified"),
    "Meeting": _("Meeting"),
    "Proposal": _("Proposal"),
    "Negotiation": _("Negotiation"),
    "Won": _("Won"),
    "Lost": _("Lost"),
}

STAGE_DESCRIPTIONS = {
    "Somebody worth approaching. Nothing has happened yet.": _(
        "Somebody worth approaching. Nothing has happened yet."
    ),
    "We have reached out and heard nothing back.": _("We have reached out and heard nothing back."),
    "They replied. A conversation is open and nothing is qualified yet.": _(
        "They replied. A conversation is open and nothing is qualified yet."
    ),
    "They have a need we serve, a budget, and somebody who can decide.": _(
        "They have a need we serve, a budget, and somebody who can decide."
    ),
    "A call or demo is booked or has happened.": _("A call or demo is booked or has happened."),
    "They have our numbers in writing.": _("They have our numbers in writing."),
    "Terms are being argued about. The sale is likely.": _(
        "Terms are being argued about. The sale is likely."
    ),
    "Signed. Revenue starts here.": _("Signed. Revenue starts here."),
    "Over without a sale. Say why -- it is the most useful sentence in a CRM.": _(
        "Over without a sale. Say why -- it is the most useful sentence in a CRM."
    ),
}

PIPELINE_NAMES = {"Sales": _("Sales")}
PIPELINE_DESCRIPTIONS = {
    "The default process, from first contact to a signature.": _(
        "The default process, from first contact to a signature."
    ),
}


def _lookup(table: dict, value: str) -> str:
    found = table.get(value)
    return str(found) if found is not None else value


def stage_name(value: str) -> str:
    return _lookup(STAGE_NAMES, value)


def stage_description(value: str) -> str:
    return _lookup(STAGE_DESCRIPTIONS, value)


def pipeline_name(value: str) -> str:
    return _lookup(PIPELINE_NAMES, value)


def pipeline_description(value: str) -> str:
    return _lookup(PIPELINE_DESCRIPTIONS, value)
