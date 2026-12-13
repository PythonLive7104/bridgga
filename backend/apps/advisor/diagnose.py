"""Rules over the evidence (PRD section 48).

## Why rules, not a model

"Why am I not getting customers?" has a checkable part, which is arithmetic over
the customer's own numbers, and an interpretive part, which is wording. Only the
second is given to a model. A model asked to diagnose from raw figures will
produce a confident paragraph whether or not the figures support one, and the
customer cannot tell the difference. A rule cannot say "your bounce rate is high"
when it is not, and it says what it measured and what threshold it applied.

## Thresholds are rules of thumb, and say so

The cut-offs below are not benchmarks of the customer's market, which this
product does not have. They are the points at which a figure is worth looking
at. Each finding states its rule, so a customer who thinks it is wrong can see
exactly why it fired.

## Too little data is an answer

A rate over twelve messages is noise. Below the minimum, the rule does not fire
and is listed as ``insufficient`` with how much more is needed, rather than
being silently dropped or, worse, evaluated.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from django.utils.translation import gettext as _
from django.utils.translation import ngettext

MIN_PROSPECTS = 20
MIN_SENT = 50
MIN_REPLIES = 10
MIN_POSITIVE = 5
MIN_MEETINGS = 5

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}

#: The order of the work. An earlier break makes every later number look worse
#: than it is, so earlier findings sort first within a severity.
AREA_ORDER = [
    "icp",
    "targeting",
    "signals",
    "deliverability",
    "messaging",
    "replies",
    "qualification",
    "meetings",
    "closing",
]


@dataclass
class Finding:
    id: str
    area: str
    severity: str
    statement: str
    #: The figures behind it, each with what it is out of.
    facts: list[dict[str, Any]] = field(default_factory=list)
    #: The threshold applied, in words.
    rule: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _fact(label: str, value: int, of: int | None = None) -> dict[str, Any]:
    return {"label": label, "value": value, "of": of}


def _pct(part: int, whole: int) -> str:
    return f"{part / whole * 100:.0f}%" if whole else "0%"


def diagnose(facts: dict[str, Any]) -> dict[str, Any]:
    findings: list[Finding] = []
    insufficient: list[dict[str, Any]] = []

    def need(area: str, what: str, have: int, needed: int) -> None:
        insufficient.append({"area": area, "what": what, "have": have, "need": needed})

    prospects, sent = facts["prospects"], facts["sent"]

    # --- Nothing to diagnose yet: say where setup stands ---------------------
    if sent == 0:
        if facts["icps"] == 0:
            findings.append(
                Finding(
                    "no_icp",
                    "icp",
                    "high",
                    _(
                        "No ideal customer profile has been defined, so nothing "
                        "says who to look for."
                    ),
                    [_fact(_("ICPs defined"), 0)],
                    _("Fires when there are no ICPs."),
                )
            )
        if prospects == 0:
            findings.append(
                Finding(
                    "no_prospects",
                    "targeting",
                    "high",
                    _("There are no prospects yet, so there is nobody to write to."),
                    [_fact(_("Prospects"), 0)],
                    _("Fires when there are no prospects."),
                )
            )
        else:
            findings.append(
                Finding(
                    "nothing_sent",
                    "messaging",
                    "high",
                    ngettext(
                        "%(count)d prospect is waiting, but no message has been sent, so "
                        "there is no result to diagnose.",
                        "%(count)d prospects are waiting, but no message has been sent, so "
                        "there is no result to diagnose.",
                        prospects,
                    )
                    % {"count": prospects},
                    [_fact(_("Prospects"), prospects), _fact(_("Messages sent"), 0)],
                    _("Fires when prospects exist and nothing has been sent."),
                )
            )
        return _result("setup", findings, insufficient)

    # --- Audience ------------------------------------------------------------
    if prospects >= MIN_PROSPECTS:
        if facts["prospects_with_email"] / prospects < 0.5:
            findings.append(
                Finding(
                    "audience_unreachable",
                    "targeting",
                    "medium",
                    _(
                        "Only %(have)d of %(total)d prospects have an "
                        "email address, so most of the list cannot be written to."
                    )
                    % {"have": facts["prospects_with_email"], "total": prospects},
                    [_fact(_("Prospects with an email"), facts["prospects_with_email"], prospects)],
                    _("Fires when under half of at least 20 prospects have an email."),
                )
            )
        companies = facts["companies"]
        if companies and facts["companies_with_signal"] / companies < 0.2:
            findings.append(
                Finding(
                    "few_buying_signals",
                    "signals",
                    "low",
                    _(
                        "Only %(have)d of %(total)d companies show a "
                        "current buying signal, so most outreach goes to companies with no sign "
                        "they are in the market."
                    )
                    % {"have": facts["companies_with_signal"], "total": companies},
                    [
                        _fact(
                            _("Companies with a live signal"),
                            facts["companies_with_signal"],
                            companies,
                        )
                    ],
                    _("Fires when under a fifth of the companies have a live signal."),
                )
            )
    else:
        need("targeting", _("prospects to judge the audience"), prospects, MIN_PROSPECTS)

    # --- Deliverability and reply rate --------------------------------------
    if sent >= MIN_SENT:
        if facts["bounced"] / sent > 0.05:
            findings.append(
                Finding(
                    "bounce_rate_high",
                    "deliverability",
                    "high",
                    _(
                        "%(bounced)d of %(sent)d messages bounced "
                        "(%(pct)s). Bounces waste sends and damage the "
                        "sending address's reputation, which makes every later message less "
                        "likely to arrive."
                    )
                    % {
                        "bounced": facts["bounced"],
                        "sent": sent,
                        "pct": _pct(facts["bounced"], sent),
                    },
                    [_fact(_("Messages that bounced"), facts["bounced"], sent)],
                    _("Fires when more than 5% of at least 50 messages bounced."),
                )
            )
        rate = facts["replies"] / sent
        if rate < 0.01:
            findings.append(
                Finding(
                    "low_reply_rate",
                    "messaging",
                    "high" if rate < 0.005 else "medium",
                    _(
                        "%(replies)d replies from %(sent)d messages "
                        "(%(pct).1f%%). Few people are answering."
                    )
                    % {
                        "replies": facts["replies"],
                        "sent": sent,
                        "pct": facts["replies"] / sent * 100,
                    },
                    [_fact(_("Replies from people"), facts["replies"], sent)],
                    _("Fires when under 1% of at least 50 messages got a reply."),
                )
            )
    else:
        need("messaging", _("messages sent before a reply rate means anything"), sent, MIN_SENT)

    # --- What the replies say -------------------------------------------------
    classified = facts["replies_classified"]
    if classified >= MIN_REPLIES:
        if facts["declined_replies"] / classified > 0.6:
            findings.append(
                Finding(
                    "replies_say_wrong_audience",
                    "targeting",
                    "high",
                    _(
                        "%(declined)d of %(total)d replies say 'not interested' "
                        "or 'wrong person'. The people being reached are mostly not the right ones."
                    )
                    % {"declined": facts["declined_replies"], "total": classified},
                    [
                        _fact(
                            _("Declined or wrong-person replies"),
                            facts["declined_replies"],
                            classified,
                        )
                    ],
                    _(
                        "Fires when over 60% of at least 10 classified replies decline or name "
                        "the wrong person."
                    ),
                )
            )
        if facts["hostile_replies"] / classified > 0.25:
            findings.append(
                Finding(
                    "replies_hostile",
                    "messaging",
                    "medium",
                    _(
                        "%(hostile)d of %(total)d replies are unsubscribes, "
                        "angry or spam complaints. The message, or who it goes to, "
                        "is landing badly."
                    )
                    % {"hostile": facts["hostile_replies"], "total": classified},
                    [
                        _fact(
                            _("Unsubscribe, angry or spam replies"),
                            facts["hostile_replies"],
                            classified,
                        )
                    ],
                    _("Fires when over 25% of at least 10 classified replies are hostile."),
                )
            )
        if facts["positive_replies"] / classified < 0.1:
            findings.append(
                Finding(
                    "few_positive_replies",
                    "replies",
                    "medium",
                    _("Only %(have)d of %(total)d replies show interest.")
                    % {"have": facts["positive_replies"], "total": classified},
                    [_fact(_("Interested replies"), facts["positive_replies"], classified)],
                    _("Fires when under 10% of at least 10 classified replies are interested."),
                )
            )
        if facts["objections"] / classified >= 0.3:
            findings.append(
                Finding(
                    "objections_dominate",
                    "messaging",
                    "info",
                    _(
                        "%(count)d of %(total)d replies raise an objection. "
                        "Those people are still in the conversation and told you what is "
                        "in the way."
                    )
                    % {"count": facts["objections"], "total": classified},
                    [_fact(_("Objection replies"), facts["objections"], classified)],
                    _("Fires when at least 30% of at least 10 classified replies are objections."),
                )
            )
    elif facts["replies"] >= MIN_REPLIES:
        need("replies", _("classified replies to read a pattern from"), classified, MIN_REPLIES)
    else:
        need(
            "replies",
            _("replies before their content says anything"),
            facts["replies"],
            MIN_REPLIES,
        )

    # --- What happens after interest -----------------------------------------
    positive = facts["positive_replies"]
    if positive >= MIN_POSITIVE:
        if facts["opportunities"] < positive * 0.3:
            findings.append(
                Finding(
                    "positive_replies_not_followed_up",
                    "qualification",
                    "high",
                    _(
                        "%(positive)d replies show interest but only %(opportunities)d "
                        "opportunities exist. Interested people are not being taken forward."
                    )
                    % {"positive": positive, "opportunities": facts["opportunities"]},
                    [_fact(_("Opportunities"), facts["opportunities"], positive)],
                    _(
                        "Fires when opportunities number under 30% of at least 5 "
                        "interested replies."
                    ),
                )
            )
        if facts["meetings"] == 0:
            findings.append(
                Finding(
                    "interest_not_becoming_meetings",
                    "meetings",
                    "high",
                    _("%(positive)d replies show interest and no meeting has been booked.")
                    % {"positive": positive},
                    [_fact(_("Meetings booked"), 0, positive)],
                    _("Fires when at least 5 replies are interested and no meeting exists."),
                )
            )
    else:
        need(
            "qualification",
            _("interested replies before follow-up can be judged"),
            positive,
            MIN_POSITIVE,
        )

    shown = facts["meetings_held"] + facts["meetings_no_show"]
    if shown >= MIN_MEETINGS:
        if facts["meetings_no_show"] / shown > 0.3:
            findings.append(
                Finding(
                    "high_no_show",
                    "meetings",
                    "medium",
                    _("%(count)d of %(total)d meetings that should have happened did not.")
                    % {"count": facts["meetings_no_show"], "total": shown},
                    [_fact(_("No-shows"), facts["meetings_no_show"], shown)],
                    _("Fires when over 30% of at least 5 finished meetings were no-shows."),
                )
            )
        if facts["meetings_held"] >= MIN_MEETINGS and facts["deals_won"] == 0:
            findings.append(
                Finding(
                    "meetings_not_closing",
                    "closing",
                    "medium",
                    _(
                        "%(held)d meetings were held and no deal has been won. "
                        "That points at the sales conversation, the offer or the fit, which "
                        "this advisor cannot see: it has no view of pricing or of what is said "
                        "on calls."
                    )
                    % {"held": facts["meetings_held"]},
                    [_fact(_("Deals won"), 0, facts["meetings_held"])],
                    _("Fires when at least 5 meetings were held and no deal is won."),
                )
            )
    else:
        need(
            "meetings",
            _("finished meetings before attendance or closing can be judged"),
            shown,
            MIN_MEETINGS,
        )

    return _result("performance", findings, insufficient)


def _result(
    mode: str, findings: list[Finding], insufficient: list[dict[str, Any]]
) -> dict[str, Any]:
    findings.sort(
        key=lambda f: (
            SEVERITY_ORDER[f.severity],
            AREA_ORDER.index(f.area) if f.area in AREA_ORDER else 99,
        )
    )
    return {
        "mode": mode,
        "findings": [f.as_dict() for f in findings],
        "insufficient": insufficient,
        # Named in the report so a customer does not assume they were covered.
        "not_assessed": [
            {
                "area": "website",
                "reason": _(
                    "This advisor does not read your website. The free website audit does."
                ),
            },
            {
                "area": "pricing",
                "reason": _(
                    "Pricing is not recorded anywhere in the product, so it cannot be judged."
                ),
            },
            {
                "area": "your market",
                "reason": _(
                    "Thresholds here are rules of thumb. There is no benchmark of your "
                    "industry behind them."
                ),
            },
        ],
    }
