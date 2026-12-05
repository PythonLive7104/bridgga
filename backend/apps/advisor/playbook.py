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

PLAYBOOK: dict[str, dict[str, Any]] = {
    "no_icp": {
        "action": "Write down who you sell to: industries, company size, countries, and the "
        "job titles that buy. Everything else is aimed with this.",
        "experiment": None,
    },
    "no_prospects": {
        "action": "Import a list of companies and contacts that fit your ideal customer, or "
        "build one from people you already know are a fit.",
        "experiment": None,
    },
    "nothing_sent": {
        "action": "Create a campaign for a small, well-chosen group of prospects and send it. "
        "Twenty to fifty messages will tell you more than more planning.",
        "experiment": None,
    },
    "audience_unreachable": {
        "action": "Find email addresses for the prospects that lack one, or drop them from "
        "the list. A prospect you cannot contact is not a prospect yet.",
        "experiment": None,
    },
    "few_buying_signals": {
        "action": "Start with the companies that show a current buying signal, and hold the "
        "rest back until you have seen how the signalled ones respond.",
        "experiment": {
            "hypothesis": "Companies with a live buying signal reply more than companies without.",
            "change": "Send the same message to a group with signals and a group without.",
            "measure": "Reply rate in each group, after at least 50 messages each.",
        },
    },
    "bounce_rate_high": {
        "action": "Pause sending to the addresses that bounced, remove them, and verify the "
        "rest of the list before sending more. Check the sending domain's SPF, DKIM and "
        "DMARC on the Integrations page. Continuing to send at this rate damages the "
        "domain.",
        "experiment": None,
    },
    "low_reply_rate": {
        "action": "Shorten the first message and make it about the recipient's situation, "
        "not your product. End with one easy question. Check first that messages are "
        "arriving in the inbox and not spam.",
        "experiment": {
            "hypothesis": "A shorter message with one question gets more replies than the "
            "current one.",
            "change": "Add a variant of the first step with fewer words and a single question.",
            "measure": "Reply rate of each variant, after at least 50 messages each.",
        },
    },
    "replies_say_wrong_audience": {
        "action": "Read the 'not interested' and 'wrong person' replies. They say who you "
        "are reaching that you should not be. Tighten the ideal customer profile (job "
        "title, company size or industry) to exclude them.",
        "experiment": {
            "hypothesis": "A narrower audience gives a higher share of interested replies.",
            "change": "Run the same message to a narrower job title or industry.",
            "measure": "Share of replies that are interested, in each audience.",
        },
    },
    "replies_hostile": {
        "action": "Read the angry and unsubscribe replies. If they say the message felt "
        "untargeted or pushy, soften it and say why you are writing to them specifically. "
        "Make the way to opt out obvious.",
        "experiment": None,
    },
    "few_positive_replies": {
        "action": "People are answering but not with interest. Make the offer clearer: say "
        "what you do, for whom, and what they get, in the first two sentences.",
        "experiment": {
            "hypothesis": "A clearer offer in the opening lines raises the share of "
            "interested replies.",
            "change": "Add a variant that states the outcome you deliver in the first sentence.",
            "measure": "Share of replies that are interested, in each variant.",
        },
    },
    "objections_dominate": {
        "action": "Group the objections by what they say, and answer the most common one in "
        "the first message or the follow-up, before it is raised.",
        "experiment": {
            "hypothesis": "Answering the most common objection up front reduces objections.",
            "change": "Add a variant that addresses it directly.",
            "measure": "Share of replies that raise an objection, in each variant.",
        },
    },
    "positive_replies_not_followed_up": {
        "action": "Reply to every interested person within a day and create an opportunity "
        "for each. Interest that is not followed up goes cold.",
        "experiment": None,
    },
    "interest_not_becoming_meetings": {
        "action": "When someone shows interest, offer two specific times and your booking "
        "link in the same reply. Asking 'are you free sometime?' loses most of them.",
        "experiment": {
            "hypothesis": "Offering specific times converts more interested replies into meetings.",
            "change": "Reply to interested people with two times and the booking link.",
            "measure": "Meetings booked per interested reply.",
        },
    },
    "high_no_show": {
        "action": "Send a confirmation when the meeting is booked and a reminder the day "
        "before and an hour before. Keep the first meeting short.",
        "experiment": None,
    },
    "meetings_not_closing": {
        "action": "Meetings are happening and not turning into deals. Review what is said "
        "on those calls, whether the people you meet can actually buy, and whether the "
        "offer and price fit them. This advisor cannot see any of that.",
        "experiment": None,
    },
}

_FALLBACK = {"action": "Look at the figures above and decide what to change.", "experiment": None}


def entry(finding_id: str) -> dict[str, Any]:
    return PLAYBOOK.get(finding_id, _FALLBACK)


def impact(finding_id: str, facts: dict[str, Any]) -> dict[str, str]:
    """What the customer's own numbers imply. ``kind`` is ``arithmetic`` or ``none``."""
    sent, positive = facts["sent"], facts["positive_replies"]
    text = {
        "low_reply_rate": (
            f"At {sent} messages sent, each extra percentage point of reply rate is "
            f"about {max(sent // 100, 0)} more replies. That is arithmetic on your volume, "
            "not a prediction of what a change will do."
            if sent >= 100
            else ""
        ),
        "bounce_rate_high": f"{facts['bounced']} sends were lost to bounces.",
        "audience_unreachable": (
            f"{facts['prospects'] - facts['prospects_with_email']} prospects cannot be "
            "emailed at all."
        ),
        "positive_replies_not_followed_up": (
            f"{max(positive - facts['opportunities'], 0)} interested replies have no opportunity "
            "behind them."
        ),
        "interest_not_becoming_meetings": f"{positive} interested replies, no meeting booked.",
        "high_no_show": f"{facts['meetings_no_show']} meetings did not happen.",
    }.get(finding_id, "")
    return (
        {"kind": "arithmetic", "text": text} if text else {"kind": "none", "text": "Not estimated."}
    )
