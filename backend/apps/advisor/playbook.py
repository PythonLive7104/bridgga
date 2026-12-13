"""What to do about each finding, and what it would be worth (PRD section 48).

Written by people, once, so the advice exists and is sound with no model at all.
A model may reword it to fit the business (``agent.py``); it cannot replace it
with something unchecked.

## "Expected impact" is arithmetic, never a forecast

The PRD asks for expected impact. This product cannot know what a change will do,
and a made-up "+30% replies" is the kind of figure a customer plans around. So the
impact stated is only what the customer's own numbers imply: how many sends were
lost, how many interested people were not followed up. Where nothing like that can
be computed it says so.
"""

from __future__ import annotations

from typing import Any

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

PLAYBOOK: dict[str, dict[str, Any]] = {
    "no_icp": {
        "action": gettext_lazy(
            "Write down who you sell to: industries, company size, countries, and the "
            "job titles that buy. Everything else is aimed with this."
        ),
        "experiment": None,
    },
    "no_prospects": {
        "action": gettext_lazy(
            "Import a list of companies and contacts that fit your ideal customer, or "
            "build one from people you already know are a fit."
        ),
        "experiment": None,
    },
    "nothing_sent": {
        "action": gettext_lazy(
            "Create a campaign for a small, well-chosen group of prospects and send it. "
            "Twenty to fifty messages will tell you more than more planning."
        ),
        "experiment": None,
    },
    "audience_unreachable": {
        "action": gettext_lazy(
            "Find email addresses for the prospects that lack one, or drop them from "
            "the list. A prospect you cannot contact is not a prospect yet."
        ),
        "experiment": None,
    },
    "few_buying_signals": {
        "action": gettext_lazy(
            "Start with the companies that show a current buying signal, and hold the "
            "rest back until you have seen how the signalled ones respond."
        ),
        "experiment": {
            "hypothesis": gettext_lazy(
                "Companies with a live buying signal reply more than companies without."
            ),
            "change": gettext_lazy(
                "Send the same message to a group with signals and a group without."
            ),
            "measure": gettext_lazy("Reply rate in each group, after at least 50 messages each."),
        },
    },
    "bounce_rate_high": {
        "action": gettext_lazy(
            "Pause sending to the addresses that bounced, remove them, and verify the "
            "rest of the list before sending more. Check the sending domain's SPF, DKIM and "
            "DMARC on the Integrations page. Continuing to send at this rate damages the "
            "domain."
        ),
        "experiment": None,
    },
    "low_reply_rate": {
        "action": gettext_lazy(
            "Shorten the first message and make it about the recipient's situation, "
            "not your product. End with one easy question. Check first that messages are "
            "arriving in the inbox and not spam."
        ),
        "experiment": {
            "hypothesis": gettext_lazy(
                "A shorter message with one question gets more replies than the current one."
            ),
            "change": gettext_lazy(
                "Add a variant of the first step with fewer words and a single question."
            ),
            "measure": gettext_lazy("Reply rate of each variant, after at least 50 messages each."),
        },
    },
    "replies_say_wrong_audience": {
        "action": gettext_lazy(
            "Read the 'not interested' and 'wrong person' replies. They say who you "
            "are reaching that you should not be. Tighten the ideal customer profile (job "
            "title, company size or industry) to exclude them."
        ),
        "experiment": {
            "hypothesis": gettext_lazy(
                "A narrower audience gives a higher share of interested replies."
            ),
            "change": gettext_lazy("Run the same message to a narrower job title or industry."),
            "measure": gettext_lazy("Share of replies that are interested, in each audience."),
        },
    },
    "replies_hostile": {
        "action": gettext_lazy(
            "Read the angry and unsubscribe replies. If they say the message felt "
            "untargeted or pushy, soften it and say why you are writing to them specifically. "
            "Make the way to opt out obvious."
        ),
        "experiment": None,
    },
    "few_positive_replies": {
        "action": gettext_lazy(
            "People are answering but not with interest. Make the offer clearer: say "
            "what you do, for whom, and what they get, in the first two sentences."
        ),
        "experiment": {
            "hypothesis": gettext_lazy(
                "A clearer offer in the opening lines raises the share of interested replies."
            ),
            "change": gettext_lazy(
                "Add a variant that states the outcome you deliver in the first sentence."
            ),
            "measure": gettext_lazy("Share of replies that are interested, in each variant."),
        },
    },
    "objections_dominate": {
        "action": gettext_lazy(
            "Group the objections by what they say, and answer the most common one in "
            "the first message or the follow-up, before it is raised."
        ),
        "experiment": {
            "hypothesis": gettext_lazy(
                "Answering the most common objection up front reduces objections."
            ),
            "change": gettext_lazy("Add a variant that addresses it directly."),
            "measure": gettext_lazy("Share of replies that raise an objection, in each variant."),
        },
    },
    "positive_replies_not_followed_up": {
        "action": gettext_lazy(
            "Reply to every interested person within a day and create an opportunity "
            "for each. Interest that is not followed up goes cold."
        ),
        "experiment": None,
    },
    "interest_not_becoming_meetings": {
        "action": gettext_lazy(
            "When someone shows interest, offer two specific times and your booking "
            "link in the same reply. Asking 'are you free sometime?' loses most of them."
        ),
        "experiment": {
            "hypothesis": gettext_lazy(
                "Offering specific times converts more interested replies into meetings."
            ),
            "change": gettext_lazy(
                "Reply to interested people with two times and the booking link."
            ),
            "measure": gettext_lazy("Meetings booked per interested reply."),
        },
    },
    "high_no_show": {
        "action": gettext_lazy(
            "Send a confirmation when the meeting is booked and a reminder the day "
            "before and an hour before. Keep the first meeting short."
        ),
        "experiment": None,
    },
    "meetings_not_closing": {
        "action": gettext_lazy(
            "Meetings are happening and not turning into deals. Review what is said "
            "on those calls, whether the people you meet can actually buy, and whether the "
            "offer and price fit them. This advisor cannot see any of that."
        ),
        "experiment": None,
    },
}

_FALLBACK = {
    "action": gettext_lazy("Look at the figures above and decide what to change."),
    "experiment": None,
}


def entry(finding_id: str) -> dict[str, Any]:
    return PLAYBOOK.get(finding_id, _FALLBACK)


def impact(finding_id: str, facts: dict[str, Any]) -> dict[str, str]:
    """What the customer's own numbers imply. ``kind`` is ``arithmetic`` or ``none``."""
    sent, positive = facts["sent"], facts["positive_replies"]
    text = {
        "low_reply_rate": (
            _(
                "At %(sent)d messages sent, each extra percentage point of reply rate is "
                "about %(extra)d more replies. That is arithmetic on your volume, "
                "not a prediction of what a change will do."
            )
            % {"sent": sent, "extra": max(sent // 100, 0)}
            if sent >= 100
            else ""
        ),
        "bounce_rate_high": _("%(count)d sends were lost to bounces.")
        % {"count": facts["bounced"]},
        "audience_unreachable": _("%(count)d prospects cannot be emailed at all.")
        % {"count": facts["prospects"] - facts["prospects_with_email"]},
        "positive_replies_not_followed_up": _(
            "%(count)d interested replies have no opportunity behind them."
        )
        % {"count": max(positive - facts["opportunities"], 0)},
        "interest_not_becoming_meetings": _("%(count)d interested replies, no meeting booked.")
        % {"count": positive},
        "high_no_show": _("%(count)d meetings did not happen.")
        % {"count": facts["meetings_no_show"]},
    }.get(finding_id, "")
    return (
        {"kind": "arithmetic", "text": text}
        if text
        else {"kind": "none", "text": _("Not estimated.")}
    )
