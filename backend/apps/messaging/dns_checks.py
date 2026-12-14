"""SPF, DKIM and DMARC (PRD section 39).

Section 39 asks for domain verification and guidance on all three. The
guidance is the product: a customer who is told "SPF: fail" learns nothing,
and a customer who is told "your SPF record lists Google but you are sending
through Resend, so add ``include:_spf.resend.com``" can fix it this morning.

Three decisions.

**It reads what is published, it does not simulate a receiver.** Whether a
given message passes SPF depends on the sending IP, the envelope sender and
the receiver's own policy. What can be checked without sending is whether the
records exist, whether they are syntactically sound, whether they contain the
sender the customer is about to use, and whether DMARC is set to do anything.
That catches the overwhelming majority of real misconfiguration, and it
claims nothing more than it checked.

**Missing and broken are different findings.** No DMARC record at all is a
starting point; a DMARC record at ``p=none`` that has been there for a year is
a different conversation; two SPF records is an outright error that makes SPF
fail entirely and is invisible unless something looks.

**It never guesses the DKIM selector.** DKIM is published at
``<selector>._domainkey.<domain>`` and the selector is chosen by whoever sends.
Checking a list of common selectors finds some and misses others, so a miss is
reported as "not found at the selectors we know", never as "DKIM is missing".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import structlog
from django.utils.translation import gettext as _

logger = structlog.get_logger(__name__)

#: Seconds to wait per lookup. A domain with a slow resolver should not hold
#: a request open; the check is advisory and can be retried.
DNS_TIMEOUT = 5.0

#: Selectors the common providers publish under. Used to *find* a key, never
#: to conclude one is absent -- see the module docstring.
KNOWN_SELECTORS: dict[str, tuple[str, ...]] = {
    "google": ("google",),
    "microsoft": ("selector1", "selector2"),
    "resend": ("resend",),
    "sendgrid": ("s1", "s2", "em"),
    "mailgun": ("mailo", "krs", "smtp"),
    "postmark": ("pm", "pm-bounces"),
    "ses": ("amazonses",),
    "zoho": ("zoho", "zmail"),
}

#: What each provider needs in the SPF record, so the guidance can name it.
SPF_INCLUDES: dict[str, str] = {
    "google": "include:_spf.google.com",
    "microsoft": "include:spf.protection.outlook.com",
    "resend": "include:_spf.resend.com",
    "sendgrid": "include:sendgrid.net",
    "mailgun": "include:mailgun.org",
    "postmark": "include:spf.mtasv.net",
    "ses": "include:amazonses.com",
}

_SPF_ALL = re.compile(r"([-~+?])all\b")


@dataclass(slots=True)
class Finding:
    """One check, with what was found and what to do about it.

    ``status`` is ``pass``, ``warn``, ``fail`` or ``unknown``. ``unknown`` is
    a real outcome and not a failure: a DNS lookup that times out has not
    proved anything, and reporting it as a failure would send somebody to fix
    a record that is fine.
    """

    id: str
    label: str
    status: str
    detail: str
    fix: str = ""
    record: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "status": self.status,
            "detail": self.detail,
            "fix": self.fix if self.status in {"warn", "fail"} else "",
            "record": self.record,
        }


@dataclass(slots=True)
class DomainReport:
    domain: str
    provider: str = ""
    findings: list[Finding] = field(default_factory=list)

    @property
    def status(self) -> str:
        """The worst finding wins. Authentication is not an average."""
        statuses = {finding.status for finding in self.findings}
        for level in ("fail", "warn", "unknown"):
            if level in statuses:
                return level
        return "pass"

    #: Failures that mean mail from this domain will not authenticate.
    #:
    #: ``spf_includes_sender`` is in here because of a real domain that had a
    #: valid SPF record, a published DKIM key, and no mention of the provider
    #: it actually sends through. SPF then fails on every message exactly as
    #: if there were no record at all -- so "has an SPF record" is not the
    #: question, "names this sender" is.
    BLOCKING = frozenset(
        {
            "spf_present",
            "spf_single",
            "spf_includes_sender",
            "spf_all",
            "dkim_present",
            "mx_present",
        }
    )

    @property
    def ready_to_send(self) -> bool:
        """Whether this domain is safe to send from today.

        SPF and DKIM are the two a receiver checks. DMARC at ``p=none`` is a
        warning rather than a blocker: it is the correct first step and
        plenty of well-run domains sit there while they watch the reports.
        """
        failures = {finding.id for finding in self.findings if finding.status == "fail"}
        return not failures & self.BLOCKING

    def as_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "provider": self.provider,
            "status": self.status,
            "ready_to_send": self.ready_to_send,
            "findings": [finding.as_dict() for finding in self.findings],
        }


def _resolve_txt(name: str) -> list[str]:
    """TXT records at a name, or an empty list.

    Each record is joined from its strings, because a TXT value longer than
    255 characters is published as several and a DKIM key always is. Treating
    them separately is the classic way to report a valid key as malformed.
    """
    import dns.resolver

    try:
        resolver = dns.resolver.Resolver()
        resolver.timeout = DNS_TIMEOUT
        resolver.lifetime = DNS_TIMEOUT
        answers = resolver.resolve(name, "TXT")
    except Exception:
        return []

    records: list[str] = []
    for answer in answers:
        parts = getattr(answer, "strings", None) or []
        records.append("".join(part.decode("utf-8", "replace") for part in parts))
    return records


def _resolve_mx(name: str) -> list[str]:
    import dns.resolver

    try:
        resolver = dns.resolver.Resolver()
        resolver.timeout = DNS_TIMEOUT
        resolver.lifetime = DNS_TIMEOUT
        answers = resolver.resolve(name, "MX")
    except Exception:
        return []
    return [str(answer.exchange).rstrip(".") for answer in answers]


def check_spf(
    domain: str, *, provider: str = "", records: list[str] | None = None
) -> list[Finding]:
    """Whether the domain publishes one sound SPF record naming this sender."""
    txt = records if records is not None else _resolve_txt(domain)
    spf = [record for record in txt if record.lower().startswith("v=spf1")]

    if not spf:
        return [
            Finding(
                id="spf_present",
                label="SPF",
                status="fail",
                detail="No SPF record published.",
                fix=_("Add a TXT record at the domain root: v=spf1 %(include)s ~all")
                % {"include": SPF_INCLUDES.get(provider, "include:your-provider")},
            )
        ]

    findings: list[Finding] = [
        Finding(
            id="spf_present",
            label="SPF",
            status="pass",
            detail="SPF record published.",
            record=spf[0],
        )
    ]

    if len(spf) > 1:
        # Two SPF records is a permanent error: receivers treat it as
        # permerror and SPF fails entirely. Invisible unless something looks.
        findings.append(
            Finding(
                id="spf_single",
                label="SPF is unique",
                status="fail",
                detail=_("%(count)d SPF records found. Receivers treat this as an error.")
                % {"count": len(spf)},
                fix="Merge them into one record. A domain may publish exactly one v=spf1 TXT.",
            )
        )

    record = spf[0]
    expected = SPF_INCLUDES.get(provider, "")
    if expected and expected not in record.lower():
        findings.append(
            Finding(
                id="spf_includes_sender",
                label="SPF names this sender",
                status="fail",
                detail=_("The record does not include %(expected)s.") % {"expected": expected},
                fix=_("Add %(expected)s to the existing record, before the all mechanism.")
                % {"expected": expected},
                record=record,
            )
        )

    qualifier = _SPF_ALL.search(record)
    if not qualifier:
        findings.append(
            Finding(
                id="spf_all",
                label="SPF ends with an all mechanism",
                status="warn",
                detail="The record has no all mechanism, so unlisted senders are neutral.",
                fix="End the record with ~all (soft fail) or -all (hard fail).",
                record=record,
            )
        )
    elif qualifier.group(1) == "+":
        findings.append(
            Finding(
                id="spf_all",
                label="SPF ends with an all mechanism",
                status="fail",
                detail="The record ends with +all, which authorises the entire internet.",
                fix="Replace +all with ~all, or -all once you are confident of the list.",
                record=record,
            )
        )

    # Each include costs a DNS lookup and the limit is ten; past it, SPF
    # permerrors for everybody.
    lookups = len(re.findall(r"\b(include|a|mx|ptr|exists|redirect)[:=]", record.lower()))
    if lookups > 10:
        findings.append(
            Finding(
                id="spf_lookups",
                label="SPF lookup limit",
                status="fail",
                detail=_("About %(lookups)d DNS lookups; the limit is 10.") % {"lookups": lookups},
                fix="Flatten or remove includes. Over the limit, SPF fails for every message.",
                record=record,
            )
        )
    return findings


def check_dkim(
    domain: str, *, provider: str = "", selectors: list[str] | None = None, lookup: Any = None
) -> list[Finding]:
    """Look for a DKIM key at the selectors this provider is known to use."""
    resolve = lookup or _resolve_txt
    candidates = list(selectors or KNOWN_SELECTORS.get(provider, ()) or [])
    if not candidates:
        candidates = sorted({name for names in KNOWN_SELECTORS.values() for name in names})

    for selector in candidates:
        records = resolve(f"{selector}._domainkey.{domain}")
        key = next((record for record in records if "p=" in record), "")
        if key:
            return [
                Finding(
                    id="dkim_present",
                    label="DKIM",
                    status="pass",
                    detail=_("Key published at selector %(selector)s.") % {"selector": selector},
                    record=key[:120],
                )
            ]

    return [
        Finding(
            id="dkim_present",
            label="DKIM",
            # Not "fail with certainty": the selector is chosen by the sender
            # and this only knows the common ones.
            status="fail" if provider else "unknown",
            detail=(
                _("No key found at the selectors used by %(provider)s.") % {"provider": provider}
                if provider
                else "No key found at any selector we know. Yours may use a different one."
            ),
            fix=(
                "Publish the DKIM record your provider gave you. Without it, "
                "receivers cannot verify that the message was not altered, and "
                "DMARC cannot pass on alignment."
            ),
        )
    ]


def check_dmarc(domain: str, *, records: list[str] | None = None) -> list[Finding]:
    """Whether DMARC is published and whether it actually does anything."""
    txt = records if records is not None else _resolve_txt(f"_dmarc.{domain}")
    dmarc = next((record for record in txt if record.lower().startswith("v=dmarc1")), "")

    if not dmarc:
        return [
            Finding(
                id="dmarc_present",
                label="DMARC",
                status="fail",
                detail="No DMARC record published.",
                fix=(
                    "Add a TXT record at _dmarc.<domain>: "
                    "v=DMARC1; p=none; rua=mailto:dmarc@<domain>. Start at p=none "
                    "and read the reports before tightening it."
                ),
            )
        ]

    findings = [
        Finding(
            id="dmarc_present",
            label="DMARC",
            status="pass",
            detail="DMARC record published.",
            record=dmarc,
        )
    ]

    policy = re.search(r"\bp\s*=\s*(none|quarantine|reject)", dmarc.lower())
    value = policy.group(1) if policy else ""

    if value == "none":
        findings.append(
            Finding(
                id="dmarc_policy",
                label="DMARC policy",
                status="warn",
                detail="Policy is p=none, so failures are reported but not acted on.",
                fix=(
                    "Once the reports look clean, move to p=quarantine and then "
                    "p=reject. Gmail and Yahoo require a policy for bulk senders."
                ),
                record=dmarc,
            )
        )
    elif not value:
        findings.append(
            Finding(
                id="dmarc_policy",
                label="DMARC policy",
                status="fail",
                detail="The record has no p= policy, so it is ignored.",
                fix="Add p=none to start, then tighten.",
                record=dmarc,
            )
        )

    if "rua=" not in dmarc.lower():
        findings.append(
            Finding(
                id="dmarc_reports",
                label="DMARC reporting",
                status="warn",
                detail="No rua address, so nobody receives the aggregate reports.",
                fix=(
                    "Add rua=mailto:dmarc@<domain>. Without reports there is no way "
                    "to know what is failing before you tighten the policy."
                ),
                record=dmarc,
            )
        )
    return findings


def check_domain(
    domain: str,
    *,
    provider: str = "",
    resolve_txt: Any = None,
    resolve_mx: Any = None,
) -> DomainReport:
    """Everything that can be checked about a sending domain without sending.

    The lookups are injectable so the tests can cover real records --
    including the broken ones that are hard to find in the wild -- without a
    network and without depending on somebody else's DNS staying the same.
    """
    txt_lookup = resolve_txt or _resolve_txt
    mx_lookup = resolve_mx or _resolve_mx
    domain = (domain or "").strip().lower().removeprefix("www.")

    report = DomainReport(domain=domain, provider=provider)
    if not domain or "." not in domain:
        report.findings.append(
            Finding(id="domain", label="Domain", status="fail", detail="That is not a domain name.")
        )
        return report

    mx = mx_lookup(domain)
    report.findings.append(
        Finding(
            id="mx_present",
            label="Receiving mail",
            status="pass" if mx else "warn",
            detail=(
                _("%(count)d MX record(s): %(records)s")
                % {"count": len(mx), "records": ", ".join(mx[:3])}
                if mx
                else "No MX records, so this domain cannot receive replies."
            ),
            fix=(
                "Point MX records at your mailbox provider. A domain that sends "
                "but cannot receive looks like a spammer to most filters, and "
                "you will never see the replies."
            ),
        )
    )

    report.findings += check_spf(domain, provider=provider, records=txt_lookup(domain))
    report.findings += check_dkim(domain, provider=provider, lookup=txt_lookup)
    report.findings += check_dmarc(domain, records=txt_lookup(f"_dmarc.{domain}"))

    logger.info(
        "domain_authentication_checked",
        domain=domain,
        provider=provider,
        status=report.status,
        ready=report.ready_to_send,
    )
    return report


__all__ = [
    "DNS_TIMEOUT",
    "KNOWN_SELECTORS",
    "SPF_INCLUDES",
    "DomainReport",
    "Finding",
    "check_dkim",
    "check_dmarc",
    "check_domain",
    "check_spf",
]
