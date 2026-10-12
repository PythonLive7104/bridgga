"""Finding the seven things section 64 names.

**Each detector checks something mechanical.** None of them decides whether a
message "is spam", because that is a judgement, and a judgement dressed as a
finding is the thing section 8.9 forbids: a confident label with nothing
behind it. A shortened link is a fact. An unsubscribe rate of 6% is a fact.
"This looks spammy" is an opinion, and the product has no business pausing a
customer's campaign over one.

## The thresholds, and why there are two of each

A rate that is worth **telling** somebody about is not the same as a rate
worth **stopping** them over, and the gap between them is sample size.

Gmail's published guidance for bulk senders is to stay under 0.3% complaints
and never reach 0.5%. 3.2 already warns at 0.3%. But at fifty messages sent,
0.3% is *one person* -- and pausing a campaign because one recipient clicked
the spam button would make the feature useless and resented.

So warning uses the published rate with a small floor, and stopping needs
both a harder rate and a much larger sample. Plus one absolute rule: five
complaints in a day stops sending whatever the rate says, because five people
complaining in one day means something is wrong that a percentage can hide.

## Content is checked before launch, rates while running

A link cannot become malicious after it is sent, so link and content checks
belong in the pre-launch panel where they block. A complaint rate only exists
once mail has gone out, so rate checks run on a schedule and can pause
something already running.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from django.utils import timezone

from apps.compliance.abuse_models import AbuseKind, Severity

# --------------------------------------------------------------------------- #
# Thresholds
# --------------------------------------------------------------------------- #

#: Complaint rate worth saying something about, with the floor from 3.2. One
#: bounce in three is not a 33% rate.
COMPLAIN_WARN_RATE = 0.003
COMPLAIN_WARN_MIN_SENT = 50

#: Complaint rate that stops sending. Gmail's "never reach" number, and a
#: sample large enough that it is not one person.
COMPLAIN_STOP_RATE = 0.005
COMPLAIN_STOP_MIN_SENT = 200

#: Complaints in a day that stop sending regardless of rate. Five people
#: complaining within 24 hours is a signal a percentage can hide behind a
#: large denominator.
COMPLAIN_STOP_ABSOLUTE = 5

BOUNCE_WARN_RATE = 0.05
BOUNCE_WARN_MIN_SENT = 50
#: A tenth of a list failing is a bought or stale list, not bad luck.
BOUNCE_STOP_RATE = 0.10
BOUNCE_STOP_MIN_SENT = 100

#: Blocked sends -- attempts to contact somebody who opted out -- in a window.
#: The guard stops each one, so these cost nobody anything directly; what they
#: mean is that an audience is being rebuilt from a stale list.
OPT_OUT_WARN_COUNT = 10
OPT_OUT_STOP_COUNT = 50
OPT_OUT_WINDOW = timedelta(days=7)

#: How far back the rate detectors look at daily counts.
DAILY_WINDOW = timedelta(hours=24)


# --------------------------------------------------------------------------- #
# Content patterns
# --------------------------------------------------------------------------- #

URL = re.compile(r"https?://[^\s<>\"')]+", re.IGNORECASE)

#: Shorteners. They hide the destination from the recipient *and* from us, so
#: a campaign cannot be reviewed by reading it -- and mailbox providers treat
#: them as a spam signal in their own right.
SHORTENERS = frozenset(
    {
        "bit.ly",
        "tinyurl.com",
        "goo.gl",
        "t.co",
        "ow.ly",
        "is.gd",
        "buff.ly",
        "rebrand.ly",
        "cutt.ly",
        "shorturl.at",
        "rb.gy",
        "tiny.cc",
        "lnkd.in",
        "shorte.st",
        "bl.ink",
        "s.id",
    }
)

#: A URL whose authority is a bare IP address. Legitimate senders use names.
IP_URL = re.compile(r"https?://(?:\d{1,3}\.){3}\d{1,3}(?:[:/]|$)")

#: Punycode. A homograph domain is the standard way to impersonate one.
PUNYCODE = re.compile(r"https?://[^\s/]*xn--", re.IGNORECASE)

#: The "@" trick: everything before it is userinfo, so the real host is after.
#: http://paystack.com@evil.example looks like paystack.com to a reader.
USERINFO_URL = re.compile(r"https?://[^\s/]*@", re.IGNORECASE)

#: Asking somebody to hand over access. No cold email has a reason to.
CREDENTIAL_PHRASES = (
    "verify your password",
    "confirm your password",
    "update your password",
    "enter your password",
    "verify your account",
    "confirm your account details",
    "validate your account",
    "your account will be suspended",
    "your account has been suspended",
    "unusual sign-in",
    "unusual login",
    "verify your identity",
    "confirm your bank",
    "update your payment details",
    "update your billing",
    "card has expired",
    "click here to log in",
    "click here to sign in",
    "re-enter your details",
    "one-time password",
    "otp code",
    "bvn",
)

#: Claiming to be somebody with authority over the recipient's money or
#: access. In a cold sales email this is impersonation, not marketing.
IMPERSONATION_PHRASES = (
    "on behalf of your bank",
    "from your bank",
    "payment provider",
    "we are your",
    "your it department",
    "your administrator",
    "microsoft support",
    "google security",
    "paypal",
    "revenue service",
    "tax authority",
    "central bank",
)

#: Manufactured urgency, which is only a signal *with* a link or a credential
#: ask -- plenty of honest emails say "today only".
URGENCY_PHRASES = (
    "within 24 hours",
    "immediately or",
    "final notice",
    "last warning",
    "account will be closed",
    "will be deactivated",
    "act now or",
    "failure to comply",
)

#: Email domains that exist to be thrown away. A customer signing up with one
#: is not necessarily abusive -- but it is worth a human glance, and never an
#: automatic block: real people use forwarding services.
DISPOSABLE_DOMAINS = frozenset(
    {
        "mailinator.com",
        "guerrillamail.com",
        "10minutemail.com",
        "tempmail.com",
        "throwawaymail.com",
        "yopmail.com",
        "sharklasers.com",
        "trashmail.com",
        "getnada.com",
        "temp-mail.org",
        "dispostable.com",
        "maildrop.cc",
    }
)


@dataclass
class Finding:
    """One detection, before it is stored."""

    kind: str
    severity: str
    detail: str
    fix: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)
    campaign: Any = None
    mailbox: Any = None

    @property
    def fingerprint(self) -> str:
        """Identifies the same condition across runs.

        Built from the kind and the subject, never from the numbers: a
        complaint rate that moves from 0.6% to 0.7% is the same problem, and
        including the figure would open a second finding every time it
        changed.
        """
        parts = [
            self.kind,
            str(getattr(self.campaign, "public_id", "") or ""),
            str(getattr(self.mailbox, "public_id", "") or ""),
            str(self.evidence.get("subject", "")),
        ]
        return hashlib.sha256("|".join(parts).encode()).hexdigest()


# --------------------------------------------------------------------------- #
# Rates
# --------------------------------------------------------------------------- #


def check_mailbox_rates(mailbox: Any, *, now: Any = None) -> list[Finding]:
    """Complaint and bounce rates for one mailbox (section 64).

    Reads the figures 3.7 made real. Two thresholds each, because a rate
    worth mentioning is not a rate worth stopping somebody over.
    """
    from apps.messaging.event_models import EventType, MessageEvent

    now = now or timezone.now()
    findings: list[Finding] = []
    sent = mailbox.sent_total

    if sent >= COMPLAIN_WARN_MIN_SENT and mailbox.complaint_rate >= COMPLAIN_WARN_RATE:
        stopping = sent >= COMPLAIN_STOP_MIN_SENT and (mailbox.complaint_rate >= COMPLAIN_STOP_RATE)
        findings.append(
            Finding(
                kind=AbuseKind.COMPLAINT_RATE,
                severity=Severity.SERIOUS if stopping else Severity.NOTICE,
                mailbox=mailbox,
                detail=(
                    f"{mailbox.complaint_rate:.2%} of messages from "
                    f"{mailbox.email_address} were marked as spam "
                    f"({mailbox.complained_total} of {sent})."
                ),
                fix=(
                    "Pause and review the targeting. Above 0.5% mailbox "
                    "providers filter everything from this domain, not just "
                    "this campaign."
                    if stopping
                    else "Above 0.3% providers begin filtering. Review the targeting."
                ),
                evidence={
                    "rate": round(mailbox.complaint_rate, 5),
                    "complaints": mailbox.complained_total,
                    "sent": sent,
                    "threshold": COMPLAIN_STOP_RATE if stopping else COMPLAIN_WARN_RATE,
                },
            )
        )

    # The absolute rule. Five people complaining in a day means something is
    # wrong that a large denominator can hide.
    today = MessageEvent.all_objects.filter(
        mailbox=mailbox,
        event_type=EventType.COMPLAINED,
        occurred_at__gte=now - DAILY_WINDOW,
    ).count()
    if today >= COMPLAIN_STOP_ABSOLUTE:
        findings.append(
            Finding(
                kind=AbuseKind.COMPLAINT_RATE,
                severity=Severity.SERIOUS,
                mailbox=mailbox,
                detail=(
                    f"{today} recipients marked messages from "
                    f"{mailbox.email_address} as spam in the last 24 hours."
                ),
                fix="Sending from this mailbox is paused. Review what went out today.",
                evidence={"complaints_today": today, "subject": "daily"},
            )
        )

    if sent >= BOUNCE_WARN_MIN_SENT and mailbox.bounce_rate >= BOUNCE_WARN_RATE:
        stopping = sent >= BOUNCE_STOP_MIN_SENT and mailbox.bounce_rate >= BOUNCE_STOP_RATE
        findings.append(
            Finding(
                kind=AbuseKind.BOUNCE_RATE,
                severity=Severity.SERIOUS if stopping else Severity.NOTICE,
                mailbox=mailbox,
                detail=(
                    f"{mailbox.bounce_rate:.1%} of messages from "
                    f"{mailbox.email_address} bounced "
                    f"({mailbox.bounced_total} of {sent})."
                ),
                fix=(
                    "Verify the list before sending more. A tenth of a list "
                    "failing is a stale or bought list, and continuing costs "
                    "the domain."
                    if stopping
                    else "Above 5% suggests the list is unverified."
                ),
                evidence={
                    "rate": round(mailbox.bounce_rate, 5),
                    "bounced": mailbox.bounced_total,
                    "sent": sent,
                },
            )
        )

    return findings


def check_opt_out_violations(organization: Any, *, now: Any = None) -> list[Finding]:
    """Repeated attempts to contact people who opted out (sections 63, 64).

    The guard blocks every one of these, so they cost no recipient anything
    directly. What they mean is that an audience is being rebuilt from a list
    that has not been reconciled with the suppression list -- and a customer
    doing that at scale is one import away from a real violation.
    """
    from apps.campaigns.models import Message, MessageStatus

    now = now or timezone.now()
    blocked = Message.all_objects.filter(
        organization=organization,
        status=MessageStatus.BLOCKED,
        updated_at__gte=now - OPT_OUT_WINDOW,
    ).count()

    if blocked < OPT_OUT_WARN_COUNT:
        return []

    stopping = blocked >= OPT_OUT_STOP_COUNT
    return [
        Finding(
            kind=AbuseKind.OPT_OUT_VIOLATION,
            severity=Severity.SERIOUS if stopping else Severity.NOTICE,
            detail=(
                f"{blocked} messages in the last 7 days were addressed to people "
                "who had opted out. All were blocked before sending."
            ),
            fix=(
                "Reconcile your lists against the suppression list before "
                "importing again. Exports are available in compliance settings."
            ),
            evidence={"blocked": blocked, "window_days": OPT_OUT_WINDOW.days},
        )
    ]


def check_sending_volume(organization: Any, *, now: Any = None) -> list[Finding]:
    """Sending far beyond what the connected mailboxes allow (section 64).

    Not "more than the limit" -- the scheduler enforces that and simply holds
    the rest. This looks for a pattern the limits cannot express: an audience
    so far beyond the capacity that the campaign will take months, which is
    usually a sign somebody imported a list rather than built one.
    """
    from apps.campaigns.models import SENDABLE_STATUSES, Campaign, Enrollment, EnrollmentStatus
    from apps.messaging.models import MailboxConnection, MailboxStatus

    now = now or timezone.now()
    capacity = sum(
        mailbox.allowance_for()
        for mailbox in MailboxConnection.all_objects.filter(
            organization=organization, status=MailboxStatus.CONNECTED
        )
    )
    if capacity <= 0:
        return []

    findings: list[Finding] = []
    for campaign in Campaign.all_objects.filter(
        organization=organization, status__in=SENDABLE_STATUSES
    ):
        active = Enrollment.all_objects.filter(
            campaign=campaign, status=EnrollmentStatus.ACTIVE
        ).count()
        if not active:
            continue
        days = -(-active // capacity)
        if days < 90:
            continue
        findings.append(
            Finding(
                kind=AbuseKind.EXCESSIVE_SENDING,
                severity=Severity.NOTICE,
                campaign=campaign,
                detail=(
                    f"{campaign.name} has {active:,} people enrolled and the "
                    f"connected mailboxes can send {capacity:,} a day, so it "
                    f"would take about {days} days to work through once."
                ),
                fix=(
                    "Narrow the audience or connect another mailbox. A reason to "
                    "contact somebody is stale long before three months."
                ),
                evidence={"enrolled": active, "daily_capacity": capacity, "days": days},
            )
        )

    return findings


# --------------------------------------------------------------------------- #
# Content
# --------------------------------------------------------------------------- #


def hostname(url: str) -> str:
    match = re.match(r"https?://([^/:?#]+)", url or "", re.IGNORECASE)
    return (match.group(1) if match else "").lower().removeprefix("www.")


def check_links(text: str, *, label: str = "") -> list[Finding]:
    """Links whose destination is hidden or forged (section 64).

    Each of these is a fact about a URL rather than an opinion about a
    message. A shortener genuinely hides where a recipient is going, from
    them and from anybody reviewing the campaign.
    """
    findings: list[Finding] = []
    urls = URL.findall(text or "")

    shortened = sorted({hostname(url) for url in urls if hostname(url) in SHORTENERS})
    if shortened:
        findings.append(
            Finding(
                kind=AbuseKind.MALICIOUS_LINK,
                severity=Severity.SERIOUS,
                detail=(
                    f"The message uses a link shortener ({', '.join(shortened)}), "
                    "which hides where the recipient is being sent."
                ),
                fix="Link directly to the page. Shorteners are also a spam signal.",
                evidence={"hosts": shortened, "subject": label or "links"},
            )
        )

    for pattern, what, why in (
        (IP_URL, "a bare IP address", "Legitimate senders link to a domain name."),
        (
            PUNYCODE,
            "a punycode domain",
            "Homograph domains are the standard way to impersonate a brand.",
        ),
        (
            USERINFO_URL,
            "an @ before the host",
            "Everything before the @ is ignored, so the real destination is whatever follows it.",
        ),
    ):
        found = pattern.search(text or "")
        if found:
            findings.append(
                Finding(
                    kind=AbuseKind.MALICIOUS_LINK,
                    severity=Severity.CRITICAL,
                    detail=f"A link in the message uses {what}: {found.group(0)[:120]}",
                    fix=why,
                    evidence={"match": found.group(0)[:200], "subject": label or "links"},
                )
            )

    return findings


def check_content(text: str, *, label: str = "") -> list[Finding]:
    """Content that asks for access or impersonates somebody (section 64).

    Deliberately not a spam classifier. These are the phrases that have no
    legitimate place in a cold sales email: nobody selling software needs the
    recipient's password, and nobody honest claims to be their bank.

    Urgency alone is **not** a finding -- plenty of real emails say "today
    only". It counts only alongside a credential request or a link, which is
    the shape of an actual phishing attempt.
    """
    lowered = re.sub(r"\s+", " ", (text or "")).lower()
    findings: list[Finding] = []

    credentials = [phrase for phrase in CREDENTIAL_PHRASES if phrase in lowered]
    if credentials:
        findings.append(
            Finding(
                kind=AbuseKind.PHISHING_CONTENT,
                severity=Severity.CRITICAL,
                detail=(f'The message asks the recipient for account access: "{credentials[0]}".'),
                fix=(
                    "Remove it. No cold email needs a recipient's credentials, "
                    "and this is what a phishing filter is looking for."
                ),
                evidence={"phrases": credentials[:4], "subject": label or "content"},
            )
        )

    impersonation = [phrase for phrase in IMPERSONATION_PHRASES if phrase in lowered]
    if impersonation:
        findings.append(
            Finding(
                kind=AbuseKind.PHISHING_CONTENT,
                severity=Severity.CRITICAL,
                detail=(f'The message claims to be from an institution: "{impersonation[0]}".'),
                fix="Say who you actually are. This reads as impersonation.",
                evidence={"phrases": impersonation[:4], "subject": label or "content"},
            )
        )

    urgency = [phrase for phrase in URGENCY_PHRASES if phrase in lowered]
    if urgency and (credentials or URL.search(text or "")):
        findings.append(
            Finding(
                kind=AbuseKind.PHISHING_CONTENT,
                severity=Severity.SERIOUS,
                detail=(
                    f'The message combines a deadline ("{urgency[0]}") with a '
                    "link or an account request, which is the shape of a "
                    "phishing attempt."
                ),
                fix="Drop the deadline, or drop the link.",
                evidence={"phrases": urgency[:4], "subject": label or "urgency"},
            )
        )

    return findings


def check_campaign_content(campaign: Any) -> list[Finding]:
    """Every piece of copy a campaign would send."""
    findings: list[Finding] = []
    seen: set[str] = set()

    for step in campaign.steps.all().prefetch_related("variants"):
        bodies = [(f"step {step.position}", step.subject, step.body)]
        for variant in step.variants.all():
            bodies.append(
                (f"step {step.position} / {variant.label}", variant.subject, variant.body)
            )
        for label, subject, body in bodies:
            text = f"{subject}\n{body}"
            for finding in check_links(text, label=label) + check_content(text, label=label):
                finding.campaign = campaign
                if finding.fingerprint in seen:
                    continue
                seen.add(finding.fingerprint)
                findings.append(finding)

    return findings


# --------------------------------------------------------------------------- #
# Signups
# --------------------------------------------------------------------------- #


def check_signup(organization: Any) -> list[Finding]:
    """Signup patterns worth a human glance (section 64).

    **Never blocking, and never automatic.** Real people use forwarding
    services and real agencies run several workspaces. Every signal here is
    circumstantial, so the most this produces is a review request -- which is
    exactly the kind of action section 64 separates from a suspension.
    """
    from apps.organizations.models import Organization

    creator = organization.created_by
    if creator is None:
        return []

    findings: list[Finding] = []
    domain = (creator.email or "").rsplit("@", 1)[-1].lower()

    if domain in DISPOSABLE_DOMAINS:
        findings.append(
            Finding(
                kind=AbuseKind.SUSPICIOUS_SIGNUP,
                severity=Severity.NOTICE,
                detail=f"The workspace was created with a disposable email domain ({domain}).",
                fix="Worth confirming who they are before they send at volume.",
                evidence={"domain": domain, "subject": "disposable"},
            )
        )

    others = Organization.objects.filter(created_by=creator).exclude(pk=organization.pk).count()
    if others >= 3:
        findings.append(
            Finding(
                kind=AbuseKind.SUSPICIOUS_SIGNUP,
                severity=Severity.NOTICE,
                detail=(
                    f"This person has created {others + 1} workspaces. That is "
                    "normal for an agency and worth a look otherwise."
                ),
                fix="Confirm it is an agency rather than an attempt to spread sending.",
                evidence={"workspaces": others + 1, "subject": "multiple"},
            )
        )

    return findings


__all__ = [
    "BOUNCE_STOP_RATE",
    "BOUNCE_WARN_RATE",
    "COMPLAIN_STOP_ABSOLUTE",
    "COMPLAIN_STOP_RATE",
    "COMPLAIN_WARN_RATE",
    "DISPOSABLE_DOMAINS",
    "OPT_OUT_STOP_COUNT",
    "OPT_OUT_WARN_COUNT",
    "SHORTENERS",
    "Finding",
    "check_campaign_content",
    "check_content",
    "check_links",
    "check_mailbox_rates",
    "check_opt_out_violations",
    "check_sending_volume",
    "check_signup",
    "hostname",
]
