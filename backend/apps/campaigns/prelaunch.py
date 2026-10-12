"""The last screen before anything is sent (PRD sections 36 and 8.4).

Section 36 asks for five things before launch: estimated audience, estimated
AI cost, expected message volume, compliance warnings and sample messages.
This module computes all five, and section 8.4 makes the launch itself an
explicit human act -- so this is the page a person reads and then decides.

## Blocking and warning are different claims

A **warning** says "this will probably go worse than you expect". A **block**
says "we will not do this". The distinction is not severity, it is whose
problem it is:

- Nobody enrolled, no mailbox, no message written: the campaign cannot run at
  all, so launching is meaningless. Blocked.
- Recipients in a country that requires prior consent, with no consent on
  record: sending is a legal violation on the customer's behalf, and the
  product should not make it a click. Blocked, and resolvable only by changing
  the facts -- recording consent, or removing those recipients. There is
  deliberately no "I accept the risk" checkbox, because the risk is not the
  customer's alone and a checkbox is a thing people click.
- No postal address while the audience includes the United States or Canada:
  CAN-SPAM and CASL require one in the footer, and until 3.5 nothing supplied
  it at all. Blocked, and fixed by filling in one field.
- SPF that does not name the sender, a mailbox still warming up, an audience
  that will take three weeks to work through: real problems that the customer
  may have reasons about. Warned.

**The consent check is the only place consent is enforced.** The guard in 3.1
checks suppression, not consent -- and that is the right division, because
suppression is a fact about one address while consent is a judgement about a
jurisdiction, an audience and a relationship. This is where that judgement
can be put in front of a person who can act on it, which is exactly what
section 8.4 is for.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from apps.campaigns import personalization, services
from apps.campaigns.models import Enrollment, EnrollmentStatus

#: An audience that takes longer than this to work through once is a planning
#: problem worth naming. Three weeks of sending is three weeks in which the
#: reason to contact anybody goes stale.
SLOW_PASS_DAYS = 21

BLOCKING = "blocking"
WARNING = "warning"


@dataclass
class Note:
    """One thing the customer should know before launching."""

    code: str
    severity: str
    message: str
    #: How many recipients it affects, where that is the point.
    count: int = 0
    #: What to do about it, in the imperative. A warning with no action is a
    #: warning somebody learns to scroll past.
    fix: str = ""

    @property
    def blocking(self) -> bool:
        return self.severity == BLOCKING

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "count": self.count,
            "fix": self.fix,
        }


@dataclass
class Panel:
    """Everything section 36 asks for, and nothing it does not."""

    audience: int = 0
    active: int = 0
    steps: int = 0
    max_messages: int = 0
    daily_capacity: int = 0
    days_to_first_pass: int = 0
    estimated_ai_cost_micro_usd: int = 0
    personalize_mode: str = ""
    personalized_steps: int = 0
    notes: list[Note] = field(default_factory=list)
    samples: list[dict[str, Any]] = field(default_factory=list)

    @property
    def blocking(self) -> list[Note]:
        return [note for note in self.notes if note.blocking]

    @property
    def can_launch(self) -> bool:
        return not self.blocking

    def as_dict(self) -> dict[str, Any]:
        return {
            "audience": self.audience,
            "active": self.active,
            "steps": self.steps,
            # The upper bound, and labelled as one: stop_on_reply means the
            # real number is lower, and quoting the lower one would
            # understate what is being approved.
            "max_messages": self.max_messages,
            "daily_capacity": self.daily_capacity,
            "days_to_first_pass": self.days_to_first_pass,
            "estimated_ai_cost_micro_usd": self.estimated_ai_cost_micro_usd,
            "personalize_mode": self.personalize_mode,
            "personalized_steps": self.personalized_steps,
            "notes": [note.as_dict() for note in self.notes],
            "samples": self.samples,
            "can_launch": self.can_launch,
        }


def audience_countries(campaign: Any) -> Counter[str]:
    """Which countries the audience is in, by recipient.

    Read from the person first and the company second, matching how the
    scheduler resolves a recipient's timezone -- so the country this panel
    warns about is the same country the send path will act on.
    """
    counts: Counter[str] = Counter()
    rows = Enrollment.all_objects.filter(
        campaign=campaign, status=EnrollmentStatus.ACTIVE
    ).values_list("person__country", "company__country")
    for person_country, company_country in rows:
        code = (person_country or company_country or "").upper()
        counts[code or "??"] += 1
    return counts


def consent_gaps(campaign: Any, countries: Counter[str]) -> list[Note]:
    """Recipients the law says need consent we do not have.

    Counted per country, because the fix differs per country and because
    "41 recipients need consent" is a number somebody can act on while
    "consent may be required" is one they cannot.
    """
    from apps.compliance.models import ConsentRecord, address_hash, policy_for

    notes: list[Note] = []
    for code, count in sorted(countries.items()):
        if code == "??":
            continue
        policy = policy_for(code)
        if policy is None or not policy.b2b_requires_prior_consent:
            continue

        # ``policy_for`` fails closed by returning an *unsaved* strict policy
        # for a market nobody has configured. Blocking on it is right; saying
        # "recipients in Unconfigured market need prior consent" is not --
        # that asserts a fact about the law when the truth is that we have no
        # policy on file. Different problem, different fix.
        if policy.pk is None:
            notes.append(
                Note(
                    code="policy_unconfigured",
                    severity=BLOCKING,
                    count=count,
                    message=(
                        f"{count} recipient(s) are in {code}, and no sending policy "
                        "is configured for that market, so we cannot confirm a "
                        "commercial email is permitted there."
                    ),
                    fix=("Seed the regional policies, or add one for this market, then re-check."),
                )
            )
            continue

        addresses = list(
            Enrollment.all_objects.filter(campaign=campaign, status=EnrollmentStatus.ACTIVE)
            .filter(person__country=code)
            .values_list("email_at_enrollment", flat=True)
        ) + list(
            Enrollment.all_objects.filter(campaign=campaign, status=EnrollmentStatus.ACTIVE)
            .filter(person__country="", company__country=code)
            .values_list("email_at_enrollment", flat=True)
        )
        hashes = {address_hash(address) for address in addresses if address}
        if not hashes:
            continue

        consented = set(
            ConsentRecord.all_objects.filter(
                organization=campaign.organization,
                value_hash__in=hashes,
                withdrawn_at__isnull=True,
            ).values_list("value_hash", flat=True)
        )
        missing = len(hashes - consented)
        if not missing:
            continue

        notes.append(
            Note(
                code="consent_required",
                severity=BLOCKING,
                count=missing,
                message=(
                    f"{missing} recipient(s) in {policy.name} need prior consent "
                    f"before a commercial email, and we have none on record."
                ),
                fix=(
                    "Record the consent you hold for these addresses, or remove "
                    f"them from the audience. {policy.law}".strip()
                ),
            )
        )
    return notes


def postal_address_gap(campaign: Any, countries: Counter[str]) -> Note | None:
    """A footer that legally needs an address, and no address to put in it."""
    from apps.compliance.models import policy_for

    if campaign.organization.postal_address.strip():
        return None

    affected = 0
    names: list[str] = []
    for code, count in countries.items():
        if code == "??":
            continue
        policy = policy_for(code)
        # An unconfigured market is reported by ``consent_gaps`` as exactly
        # that. Counting it here too would blame a missing postal address for
        # a missing policy and give the customer the wrong thing to fix.
        if policy is None or policy.pk is None or not policy.postal_address_required:
            continue
        affected += count
        if policy.name not in names:
            names.append(policy.name)

    if not affected:
        return None

    return Note(
        code="postal_address_missing",
        severity=BLOCKING,
        count=affected,
        message=(
            f"{affected} recipient(s) are in {', '.join(names)}, where every "
            "marketing email must carry a physical postal address. The "
            "workspace has none, so the footer would omit it."
        ),
        fix="Add a postal address in workspace settings.",
    )


def mailbox_notes(campaign: Any) -> list[Note]:
    """What the mailboxes themselves say about this launch."""
    from apps.campaigns import scheduler

    notes: list[Note] = []
    for mailbox in campaign.mailboxes.all():
        if not mailbox.domain_ready:
            report = mailbox.domain_report or {}
            blockers = [
                finding.get("fix") or finding.get("detail", "")
                for finding in report.get("findings", [])
                if finding.get("blocking")
            ]
            notes.append(
                Note(
                    code="domain_not_ready",
                    severity=WARNING,
                    message=(
                        f"{mailbox.domain} is not set up to authenticate mail from "
                        "this sender, so messages are likely to be filtered."
                    ),
                    fix=(blockers[0] if blockers else "Re-check the domain's DNS records."),
                )
            )
        if mailbox.is_warming_up:
            notes.append(
                Note(
                    code="mailbox_warming_up",
                    severity=WARNING,
                    count=mailbox.allowance_for(),
                    message=(
                        f"{mailbox.email_address} is still warming up and will send "
                        f"{mailbox.allowance_for()} today rather than its full "
                        f"{mailbox.daily_limit}."
                    ),
                    fix="Nothing to do -- the daily allowance grows on its own.",
                )
            )
        verdict = scheduler.mailbox_verdict(mailbox)
        if not verdict.can_send:
            notes.append(
                Note(
                    code="mailbox_cannot_send",
                    severity=WARNING,
                    message=verdict.reason,
                    fix="The scheduler will start when this clears.",
                )
            )
        if mailbox.reputation_warning:
            notes.append(
                Note(
                    code="reputation",
                    severity=WARNING,
                    message=mailbox.reputation_warning,
                    fix="Review the targeting before adding more volume.",
                )
            )
    return notes


def suppression_notes(campaign: Any) -> list[Note]:
    """Anybody in the audience who has since asked to be left alone.

    Enrolment already refuses a suppressed address, so this catches the gap
    between then and now -- somebody who unsubscribed from a different
    campaign last week. The guard would block them at send time regardless;
    saying so here means the audience number on this page is honest.
    """
    from apps.compliance.guard import Suppressed, assert_sendable

    blocked = 0
    for enrollment in Enrollment.all_objects.filter(
        campaign=campaign, status=EnrollmentStatus.ACTIVE
    ).select_related("person", "organization"):
        try:
            assert_sendable(
                organization=campaign.organization,
                address=enrollment.email_at_enrollment or enrollment.person.email,
                channel=campaign.channel,
                person=enrollment.person,
            )
        except Suppressed:
            blocked += 1

    if not blocked:
        return []
    return [
        Note(
            code="suppressed_in_audience",
            severity=WARNING,
            count=blocked,
            message=(
                f"{blocked} enrolled recipient(s) have opted out since being "
                "added. They will be skipped, not sent to."
            ),
            fix="Nothing to do -- the send path blocks them.",
        )
    ]


def abuse_notes(campaign: Any) -> list[Note]:
    """Content section 64 will not let out of the building.

    Checked here rather than while sending, because a link cannot become
    malicious after the fact -- and because a campaign stopped mid-flight has
    already put the message in somebody's inbox. A shortened link is a
    warning: it hurts deliverability and hides the destination, but plenty of
    honest senders use one. A phishing phrase or a forged host is a block.
    """
    from apps.compliance import abuse_detectors as detectors
    from apps.compliance.abuse_models import Severity

    notes: list[Note] = []
    for finding in detectors.check_campaign_content(campaign):
        notes.append(
            Note(
                code=finding.kind,
                severity=BLOCKING if finding.severity == Severity.CRITICAL else WARNING,
                message=finding.detail,
                fix=finding.fix,
            )
        )
    return notes


def build(*, campaign: Any, with_samples: bool = True, provider: Any = None) -> Panel:
    """The whole panel.

    ``with_samples`` is honoured because samples cost money: a caller polling
    this page for the audience count should not spend three model calls each
    time it refreshes.
    """
    numbers = services.estimate(campaign=campaign)
    countries = audience_countries(campaign)

    notes = [
        Note(
            code="not_ready",
            severity=BLOCKING,
            message=problem,
            fix="",
        )
        for problem in numbers["problems"]
    ]
    notes += consent_gaps(campaign, countries)
    gap = postal_address_gap(campaign, countries)
    if gap is not None:
        notes.append(gap)
    notes += suppression_notes(campaign)
    notes += mailbox_notes(campaign)
    notes += abuse_notes(campaign)

    days = numbers["days_to_first_pass"]
    if days and days > SLOW_PASS_DAYS:
        notes.append(
            Note(
                code="slow_pass",
                severity=WARNING,
                count=days,
                message=(
                    f"At today's sending limits this audience takes {days} days to "
                    "work through once, by which time the reason to contact the "
                    "last of them will be stale."
                ),
                fix="Connect another mailbox, or narrow the audience.",
            )
        )

    samples: list[dict[str, Any]] = []
    if with_samples:
        samples = personalization.preview(campaign=campaign, provider=provider)

    return Panel(
        audience=numbers["audience"],
        active=numbers["active"],
        steps=numbers["steps"],
        max_messages=numbers["max_messages"],
        daily_capacity=numbers["daily_capacity"],
        days_to_first_pass=days,
        estimated_ai_cost_micro_usd=numbers["estimated_ai_cost_micro_usd"],
        personalize_mode=numbers["personalize_mode"],
        personalized_steps=numbers["personalized_steps"],
        notes=notes,
        samples=samples,
    )


__all__ = [
    "BLOCKING",
    "SLOW_PASS_DAYS",
    "WARNING",
    "Note",
    "Panel",
    "audience_countries",
    "build",
    "consent_gaps",
    "mailbox_notes",
    "postal_address_gap",
    "suppression_notes",
]
