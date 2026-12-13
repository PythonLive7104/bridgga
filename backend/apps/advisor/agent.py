"""The growth advisor (PRD section 48): "Why aren't I getting customers?"

## What the model does, and what it does not

1. **Evidence** (``evidence.py``): counts from the customer's own workspace.
2. **Findings** (``diagnose.py``): fixed rules over those counts. A finding is
   never written by a model.
3. **Advice** (``playbook.py``): written once, by people.
4. **Wording** (here, optionally): a model puts the findings into plain words for
   this business and says which matters most.

Step 4 is checked. It may cite only the ids it was given, and any number in its
wording that is not already in the findings causes that wording to be discarded
in favour of the playbook's. With no model available, over budget, or failing,
the report is the same report in the playbook's words. It never fails for want of
a model.

Asking twice with nothing changed returns the saved report and costs nothing.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import timedelta
from typing import Any

import structlog
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from apps.advisor import diagnose as diagnosis
from apps.advisor import evidence, playbook
from apps.advisor.models import AdvisorReport
from apps.ai.runner import run_prompt
from apps.common.tenancy import unscoped

logger = structlog.get_logger(__name__)

#: How long an unchanged report is returned as it is.
FRESH_FOR = timedelta(hours=24)
MAX_RECOMMENDATIONS = 6
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _numbers_in(value: Any) -> set[str]:
    return set(_NUMBER.findall(json.dumps(value, default=str).replace(",", "")))


def _grounded(text: str, allowed: set[str]) -> bool:
    return all(n in allowed for n in _NUMBER.findall(text.replace(",", "")))


def _hash(facts: dict[str, Any], findings: list[dict[str, Any]]) -> str:
    # The language is part of the identity: a report written in English is not
    # the answer to someone now reading the product in French.
    blob = json.dumps(
        {
            "facts": facts,
            "ids": [f["id"] for f in findings],
            "language": translation.get_language() or "en",
        },
        sort_keys=True,
    )
    return hashlib.sha256(blob.encode()).hexdigest()


def _summary(mode: str, findings: list[dict[str, Any]], insufficient: list[dict[str, Any]]) -> str:
    if mode == "setup":
        lead = findings[0]["statement"] if findings else _("Nothing has been sent yet.")
        return _(
            "There is no result to diagnose yet, so this is where setup stands. "
            "The first thing in the way: %(lead)s"
        ) % {"lead": lead}
    if not findings:
        thin = (
            _(" Several things cannot be judged yet because there is too little data.")
            if insufficient
            else ""
        )
        return _(
            "Nothing in the figures we can read is clearly broken.%(thin)s That is not the "
            "same as everything being fine: this checks only what is listed below."
        ) % {"thin": thin}
    first = findings[0]["statement"]
    rest = len(findings) - 1
    more = (
        " "
        + ngettext(
            "%(count)d other thing also stands out.",
            "%(count)d other things also stand out.",
            rest,
        )
        % {"count": rest}
        if rest
        else ""
    )
    return _("The earliest problem we can see: %(first)s%(more)s") % {"first": first, "more": more}


def _recommendations(findings: list[dict[str, Any]], facts: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for f in findings[:MAX_RECOMMENDATIONS]:
        entry = playbook.entry(f["id"])
        out.append(
            {
                "finding_id": f["id"],
                "area": f["area"],
                "severity": f["severity"],
                "because": f["statement"],
                "action": str(entry["action"]),
                "impact": playbook.impact(f["id"], facts),
                "experiment": (
                    {key: str(value) for key, value in entry["experiment"].items()}
                    if entry["experiment"]
                    else None
                ),
                "worded_by": "playbook",
            }
        )
    return out


def _apply_ai(*, organization: Any, report: dict[str, Any], provider: Any) -> tuple[bool, str, str]:
    """Let a model reword the report. Returns (used, prompt pin, note)."""
    from apps.billing.spend import SpendCapReached

    findings = report["findings"]
    allowed = _numbers_in(findings)
    ids = {f["id"] for f in findings}
    payload = [
        {k: f[k] for k in ("id", "area", "severity", "statement", "facts")} for f in findings
    ]
    try:
        result = run_prompt(
            organization=organization,
            prompt="growth_advisor",
            user_content=json.dumps({"findings": payload}),
            feature="growth_advisor",
            provider=provider,
            untrusted=False,
        )
    except SpendCapReached as exc:
        return False, "", _("The AI wording was skipped: %(reason)s") % {"reason": str(exc)[:200]}
    except Exception as exc:
        logger.warning("advisor_ai_failed", error=type(exc).__name__)
        return False, "", _("The AI wording failed, so the standard advice is shown.")

    advice = result.output
    used = False
    dropped = 0

    if advice.summary and _grounded(advice.summary, allowed):
        report["summary"] = advice.summary
        used = True
    elif advice.summary:
        dropped += 1

    by_id = {r["finding_id"]: r for r in report["recommendations"]}
    for note in advice.notes:
        rec = by_id.get(note.finding_id)
        if rec is None or note.finding_id not in ids or not note.advice.strip():
            dropped += 1
            continue
        if not _grounded(note.advice, allowed):
            dropped += 1
            continue
        rec["action"] = note.advice.strip()
        rec["worded_by"] = "ai"
        used = True

    order = [i for i in advice.priority if i in by_id]
    if order:
        rank = {fid: n for n, fid in enumerate(order)}
        report["recommendations"].sort(key=lambda r: rank.get(r["finding_id"], len(rank)))
        used = True

    note = (
        ngettext(
            "%(count)d piece of AI wording had numbers or ids that were not in your data "
            "and was discarded.",
            "%(count)d pieces of AI wording had numbers or ids that were not in your data "
            "and were discarded.",
            dropped,
        )
        % {"count": dropped}
        if dropped
        else ""
    )
    return used, result.job.prompt_pin, note


def ask(
    *, organization: Any, user: Any = None, refresh: bool = False, provider: Any = None
) -> tuple[AdvisorReport, bool]:
    """The report for this workspace. Returns (report, was_saved_copy)."""
    facts = evidence.gather(organization=organization)
    diagnosed = diagnosis.diagnose(facts)
    findings = diagnosed["findings"]
    digest = _hash(facts, findings)

    with unscoped():
        latest = AdvisorReport.all_objects.filter(organization=organization).first()
    if (
        latest is not None
        and not refresh
        and latest.evidence_hash == digest
        and latest.created_at > timezone.now() - FRESH_FOR
    ):
        return latest, True

    report = {
        "summary": _summary(diagnosed["mode"], findings, diagnosed["insufficient"]),
        "findings": findings,
        "recommendations": _recommendations(findings, facts),
    }

    ai_used, pin, note = False, "", ""
    # Only a real diagnosis is worth a model call. In setup mode, or when nothing
    # fired, there is nothing to reword and nothing is spent.
    # The rewording prompt writes English, so in any other language the written-by-hand
    # advice is shown as it is rather than a translation nobody checked.
    english = (translation.get_language() or "en").startswith("en")
    if (
        english
        and diagnosed["mode"] == "performance"
        and any(f["severity"] != "info" for f in findings)
    ):
        ai_used, pin, note = _apply_ai(organization=organization, report=report, provider=provider)

    with unscoped():
        saved = AdvisorReport.all_objects.create(
            organization=organization,
            asked_by=user,
            mode=diagnosed["mode"],
            evidence_hash=digest,
            facts=facts,
            findings=findings,
            insufficient=diagnosed["insufficient"],
            not_assessed=diagnosed["not_assessed"],
            summary=report["summary"],
            recommendations=report["recommendations"],
            ai_used=ai_used,
            prompt_pin=pin,
            ai_note=note,
        )
    return saved, False
