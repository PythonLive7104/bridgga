"""Writing one message for one person (PRD sections 38 and 8.9).

**The agent is not allowed to know anything.** It is given the seller's
profile, the prospect's *already verified* reason to contact, the
*already verified* personalization points, the recipient's own record, the
offer, and the template the salesperson wrote. It may argue about the seller's
product, because the seller is the authority there. It may not introduce a
single new fact about the prospect.

That constraint is what makes this safe to run four hundred times without a
human reading the output. Everything the message says about the recipient was
grounded once by the research agent in 2.13 and is grounded again here against
the material actually shown to the model.

## What is checked, and why in code rather than in the prompt

A prompt can ask for grounding. Only code can establish it, and section 8.9
requires it. Four checks, in order of how badly they fail:

1. **Fabricated quotes.** Every entry in ``grounded_in`` must appear in the
   material. A model that invents its own supporting evidence is the one
   failure mode that defeats every other safeguard, so a single fabricated
   quote rejects the whole message rather than just that claim.
2. **Unsupported openings.** An ``opening`` that asserts something with no
   surviving quote behind it is discarded. An opening is the only field
   permitted to make a claim about the recipient, so an ungrounded one is
   exactly the sentence that must not be sent.
3. **Invented numbers.** Any figure in the subject or opening must appear in
   the material. "You grew 40% last year" is the classic hallucination and
   numbers are cheap to extract and check.
4. **Template leakage.** An unrendered placeholder, a bracketed instruction,
   or a greeting addressed to somebody whose name we never had. These are not
   lies, but they are the specific tells that make a recipient certain they
   received a mail merge.

## What happens when a message fails

**It falls back to the template**, which a human wrote and approved, and the
reason is recorded on the message. Not an error, and not a gap: a campaign
that stops because an agent produced a bad sentence is worse than one that
sends the copy its owner actually authored. The customer can see which
messages were personalised and which were not, and why.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import structlog

from apps.ai import language as ai_language
from apps.ai.runner import run_prompt
from apps.ai.schemas import PersonalizedMessage
from apps.campaigns import language as language_module
from apps.intelligence.research_agents import MIN_QUOTE_CHARS, quote_is_grounded

logger = structlog.get_logger(__name__)

#: Phrases that announce a template to the person reading it. Not lies, but a
#: recipient who sees one stops reading, so a message containing one is worth
#: no more than the template it replaced.
TELLS = (
    "i hope this email finds you well",
    "i hope this finds you well",
    "hope you're doing well",
    "i wanted to reach out",
    "i wanted to touch base",
    "as you may know",
    "in today's fast-paced",
    "leading provider",
    "world-class",
    "synergy",
    "circling back",
    "as discussed",
    "per our conversation",
    "as promised",
    "following up on our",
    # The same tells in the other languages the platform writes in.
    "j'espère que vous allez bien",
    "je me permets de vous contacter",
    "n'hésitez pas à me contacter",
    "comme vous le savez",
    "dans le monde actuel",
    "leader du marché",
    "espero que esté bien",
    "me permito contactarle",
    "como usted sabe",
    "espero que esteja bem",
    "venho por este meio",
    "como sabe",
)

#: Claims of a relationship that does not exist. Worse than a tell: these are
#: false statements about shared history, and a recipient can disprove them.
FALSE_FAMILIARITY = (
    "we met",
    "we spoke",
    "last time we",
    "when we talked",
    "thanks for your time",
    "great speaking with you",
    "your colleague suggested",
    "was referred to me",
    "i've been following your company for",
    "i've been a customer",
    "we use your",
)

#: Anything that looks like an unfilled slot. A model told not to emit
#: placeholders mostly obeys; this is for the time it does not.
PLACEHOLDER = re.compile(r"(\{\{.*?\}\}|\{[a-z_]+\}|\[[A-Za-z][^\]]{2,40}\]|<[a-z_]+>)")

#: Numbers worth checking. Bare one- and two-digit integers are excluded:
#: "two things", "3 minutes", "15 minutes" are ordinary prose, and demanding
#: a source for them would reject every sensible message. A percentage, a
#: currency amount, a year or any figure of three digits or more is a specific
#: claim.
NUMERIC_CLAIM = re.compile(
    r"(?:\d[\d,]*\.?\d*\s?%"  # 40%, 12.5 %
    r"|(?:[$£€]|NGN|KES|ZAR|GHS|USD)\s?\d[\d,]*\.?\d*"  # $40,000
    r"|\b\d{3,}(?:[,.]\d+)*\b"  # 1,200  450
    r"|\b(?:19|20)\d{2}\b)",  # 1998, 2026
    re.IGNORECASE,
)


#: "Hi Daniel" when we never had a first name.
#:
#: The casing is spelled out rather than using ``IGNORECASE``, which would
#: also lower-case the ``[A-Z][a-z]+`` and match "hi there" and "hello again".
#: The capital on the following word is the whole signal: it is what
#: distinguishes a name from an ordinary greeting.
NAMED_GREETING = re.compile(
    r"\b(?:[Hh]i|[Hh]ello|[Hh]ey|[Dd]ear|[Bb]onjour|[Bb]onsoir|[Ss]alut|[Cc]her|[Cc]hère"
    r"|[Hh]ola|[Ee]stimad[oa]|[Oo]lá|[Cc]aro|[Pp]rezad[oa])\s+[A-ZÀ-Ý][a-zà-ÿ]+"
)


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().lower()


@dataclass
class Verdict:
    """Whether a generated message may be sent, and what was wrong with it."""

    accepted: bool
    problems: list[str] = field(default_factory=list)
    #: Quotes that could not be found in the material.
    fabricated_quotes: list[str] = field(default_factory=list)

    @property
    def reason(self) -> str:
        return " ".join(self.problems)[:255]


def verify(message: PersonalizedMessage, *, source: str, recipient_first_name: str = "") -> Verdict:
    """Decide whether this message is safe to send.

    Rejects rather than repairs. A message with an invented claim removed is a
    message nobody wrote, and the template is a better fallback than a
    sentence assembled by deletion.
    """
    problems: list[str] = []
    fabricated: list[str] = []

    # 1. Fabricated evidence, the failure that defeats everything else.
    for evidence in message.grounded_in:
        quote = (evidence.quote or "").strip()
        if not quote:
            problems.append("A supporting entry had no quote.")
            continue
        if not quote_is_grounded(quote, source):
            fabricated.append(quote)

    if fabricated:
        problems.append(
            f"{len(fabricated)} supporting quote(s) are not in the material shown "
            "to the model, so they were invented."
        )

    # 2. An opening that claims something with nothing behind it.
    opening = (message.opening or "").strip()
    grounded = [
        evidence
        for evidence in message.grounded_in
        if (evidence.quote or "").strip()
        and len(_normalise(evidence.quote)) >= MIN_QUOTE_CHARS
        and quote_is_grounded(evidence.quote, source)
    ]
    if opening and not grounded:
        problems.append(
            "The opening makes a claim about the recipient with no verified quote behind it."
        )

    # 3. Numbers nobody can point at. Checked on the subject and opening
    #    only: the body is about the seller's own offer, where a figure comes
    #    from the offer rather than from the prospect.
    haystack = _normalise(source)
    for fragment in (message.subject, opening):
        for found in NUMERIC_CLAIM.findall(fragment or ""):
            if _normalise(found) not in haystack:
                problems.append(f"'{found.strip()}' does not appear in the material.")

    # 4. The tells, and the lies.
    whole = _normalise(" ".join([message.subject, opening, message.body, message.call_to_action]))
    for phrase in FALSE_FAMILIARITY:
        if phrase in whole:
            problems.append(f"Claims a relationship that does not exist: '{phrase}'.")
    for phrase in TELLS:
        if phrase in whole:
            problems.append(f"Contains a template tell: '{phrase}'.")

    # 5. Template leakage.
    for fragment in (message.subject, opening, message.body, message.call_to_action):
        found = PLACEHOLDER.search(fragment or "")
        if found:
            problems.append(f"Unfilled placeholder: '{found.group(0)}'.")
            break

    # A greeting addressed to somebody whose name we never had.
    if not recipient_first_name and NAMED_GREETING.search(message.body or ""):
        problems.append("Greets the recipient by a name we do not have.")

    if not (message.body or "").strip():
        problems.append("The message has no body.")
    if not (message.subject or "").strip():
        problems.append("The message has no subject line.")

    return Verdict(accepted=not problems, problems=problems, fabricated_quotes=fabricated)


def strip_salutation(opening: str, first_name: str) -> str:
    """Remove a greeting the model added, because this function adds one.

    Found on the first real output: the platform wrote "Hi Kwame," and the
    model opened with "Kwame, I saw you are hiring...", so the message said
    the name twice in two lines. The prompt now says the greeting is added
    here, and this is the belt to that braces -- a prompt instruction is a
    request, and the cost of it being ignored is a message that reads as
    broken to the one person who matters.
    """
    text = (opening or "").strip()
    if not text:
        return ""

    pattern = r"^(?:hi|hello|hey|dear|bonjour|bonsoir|salut|hola|olá|ola)?[\s,]*"
    if first_name:
        pattern += re.escape(first_name) + r"\s*[,:;.—-]+\s*"
    else:
        pattern += r"(?:there|à vous|a todos)?\s*[,:;.—-]+\s*"

    stripped = re.sub(pattern, "", text, count=1, flags=re.IGNORECASE)
    if not stripped.strip():
        return text
    # Re-capitalise, since what followed a comma was mid-sentence.
    return stripped[0].upper() + stripped[1:]


def assemble(
    message: PersonalizedMessage, *, recipient_first_name: str = "", language: str = "en"
) -> tuple[str, str]:
    """Turn a verified message into the subject and body that get sent.

    Assembled here rather than asked of the model, so the greeting and the
    paragraph breaks are the platform's doing. A model asked for a complete
    email spends tokens on formatting and occasionally invents a signature.
    """
    parts = [language_module.greeting(language, recipient_first_name), ""]
    opening = strip_salutation(message.opening, recipient_first_name)
    if opening:
        parts += [opening, ""]
    parts += [message.body.strip(), ""]
    if (message.call_to_action or "").strip():
        parts += [message.call_to_action.strip()]
    return message.subject.strip(), "\n".join(parts).strip()


# --------------------------------------------------------------------------- #
# Context
# --------------------------------------------------------------------------- #


def build_material(*, person: Any, company: Any, offer: Any = None) -> str:
    """Everything the model may draw a claim about the prospect from.

    **This string is the definition of truth for the verification above.** A
    quote is grounded if it is in here and invented if it is not, so anything
    added to it widens what the model is allowed to assert. It deliberately
    contains the *verified* research only: the reason that survived 2.13's
    grounding check, and the personalization points that survived it too.
    Raw crawled page text is not included, because a quote from a page is not
    evidence that the quote is relevant -- that is the distinction prompt v2
    of ``prospect_research`` was written to fix.
    """
    from apps.companies.signal_models import LeadSignal
    from apps.intelligence.research_models import ProspectResearch

    parts: list[str] = ["PROSPECT"]
    parts.append(f"Company: {company.name}" if company else "Company: unknown")
    if company is not None:
        if company.industry:
            parts.append(f"Industry: {company.industry}")
        if company.country:
            parts.append(f"Country: {company.country}")
        if company.website:
            parts.append(f"Website: {company.website}")

    parts += ["", "RECIPIENT"]
    parts.append(f"Name: {person.full_name or person.first_name or '(not known)'}")
    if person.job_title:
        parts.append(f"Job title: {person.job_title}")

    research = None
    if company is not None:
        research = ProspectResearch.objects.filter(company=company).first()

    if research is not None:
        parts += ["", "VERIFIED RESEARCH"]
        if research.summary:
            parts.append(f"Summary: {research.summary}")
        if research.reason_observation:
            parts.append(f"Observation: {research.reason_observation}")
        if research.reason_implication:
            parts.append(f"Implication: {research.reason_implication}")
        for entry in research.reason_evidence or []:
            if isinstance(entry, dict) and entry.get("quote"):
                parts.append(f'Evidence quote: "{entry["quote"]}"')
        for entry in research.personalization_points or []:
            if isinstance(entry, dict):
                point = entry.get("point", "")
                quote = entry.get("source_quote", "")
                if point:
                    parts.append(f"Personalization point: {point}")
                if quote:
                    parts.append(f'Supporting quote: "{quote}"')
        if research.likely_pain:
            parts.append(f"Likely pain: {research.likely_pain}")

    if company is not None:
        signals = list(
            LeadSignal.objects.filter(company=company, dismissed_at__isnull=True).order_by(
                "-detected_at"
            )[:4]
        )
        if signals:
            parts += ["", "BUYING SIGNALS"]
            for signal in signals:
                parts.append(f"- {signal.get_signal_type_display()}: {signal.title}")
                if signal.description:
                    parts.append(f"  {signal.description}")
                for entry in signal.evidence or []:
                    if isinstance(entry, dict) and entry.get("quote"):
                        parts.append(f'  quote: "{entry["quote"]}"')

    if offer is not None:
        parts += ["", "OFFER TO MAKE", f"{offer.name}"]
        if offer.description:
            parts.append(offer.description)

    return "\n".join(part for part in parts if part)


def build_template_context(*, subject: str, body: str) -> str:
    """The salesperson's own copy, as a shape to follow rather than fill."""
    return "\n".join(
        [
            "TEMPLATE THE SALESPERSON WROTE FOR THIS STEP",
            "Follow its length, voice and structure. Do not substitute into it,",
            "and do not emit placeholders.",
            "",
            f"Subject: {subject}",
            body,
        ]
    )


# --------------------------------------------------------------------------- #
# The agent
# --------------------------------------------------------------------------- #


@dataclass
class Personalized:
    """The outcome of trying to personalise one message."""

    subject: str
    body: str
    personalized: bool
    note: str = ""
    output: Any = None
    job: Any = None


def personalize(
    *,
    organization: Any,
    person: Any,
    step: Any,
    subject: str,
    body: str,
    offer: Any = None,
    provider: Any = None,
) -> Personalized:
    """Write this message for this person, or fall back to the template.

    Never raises. Every failure -- a model error, an invented quote, a
    template tell -- returns the template with a note saying what happened,
    because a campaign that halts over one bad sentence is worse than one that
    sends the copy its owner wrote.
    """
    from apps.intelligence.research_agents import build_seller_context

    company = getattr(person, "company", None)
    material = build_material(person=person, company=company, offer=offer)
    first_name = (person.first_name or "").strip()

    language = language_module.prospect_language(person=person, company=company)
    user_content = "\n\n".join([material, build_template_context(subject=subject, body=body)])

    try:
        result = run_prompt(
            organization=organization,
            prompt="message_personalization",
            user_content=user_content,
            cacheable_context=build_seller_context(organization=organization),
            feature="message_personalization",
            subject=person,
            provider=provider,
            language_note=ai_language.recipient_note(language),
        )
    except Exception as exc:
        logger.warning(
            "personalization_failed",
            organization_id=str(organization.public_id),
            error=str(exc)[:200],
        )
        return Personalized(
            subject=subject,
            body=body,
            personalized=False,
            note=f"Used the template: {str(exc)[:180]}",
        )

    output = result.output
    verdict = verify(output, source=material, recipient_first_name=first_name)
    if not verdict.accepted:
        logger.info(
            "personalization_rejected",
            organization_id=str(organization.public_id),
            problems=verdict.problems[:3],
            fabricated=len(verdict.fabricated_quotes),
        )
        out_subject, out_body, how = translate_template_for(
            organization=organization,
            subject=subject,
            body=body,
            language=language,
            person=person,
            provider=provider,
        )
        return Personalized(
            subject=out_subject,
            body=out_body,
            personalized=False,
            note=f"Used the template{how}: {verdict.reason}",
            output=output,
            job=result.job,
        )

    written_subject, written_body = assemble(
        output, recipient_first_name=first_name, language=language or "en"
    )
    return Personalized(
        subject=written_subject,
        body=written_body,
        personalized=True,
        note=output.omitted_personalization[:255],
        output=output,
        job=result.job,
    )


# --------------------------------------------------------------------------- #
# The fallback, in the prospect's language
# --------------------------------------------------------------------------- #

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_LINK = re.compile(r"https?://[^\s)>\]]+")


def translation_problems(original_subject: str, original_body: str, translated: Any) -> list[str]:
    """What is wrong with a translated template. Empty means it may be used.

    A translation is allowed to change words and nothing else, so the figures
    and links must be the same set, no placeholder may appear, and the length
    must be in the same neighbourhood.
    """
    problems: list[str] = []
    original = f"{original_subject}\n{original_body}"
    result = f"{translated.subject}\n{translated.body}"
    if not translated.subject.strip() or not translated.body.strip():
        return ["The translation was empty."]
    if sorted(_NUMBER.findall(original)) != sorted(_NUMBER.findall(result)):
        problems.append("The figures changed in translation.")
    if set(_LINK.findall(original)) != set(_LINK.findall(result)):
        problems.append("The links changed in translation.")
    if PLACEHOLDER.search(result) and not PLACEHOLDER.search(original):
        problems.append("The translation contains a placeholder.")
    ratio = len(result) / max(len(original), 1)
    if not 0.5 <= ratio <= 2.0:
        problems.append("The translation is a very different length.")
    return problems


def translate_template_for(
    *,
    organization: Any,
    subject: str,
    body: str,
    language: str,
    person: Any = None,
    provider: Any = None,
) -> tuple[str, str, str]:
    """The template to send when personalising failed: (subject, body, note).

    Sent as written when the prospect's language is not known, is the template's
    own, or the translation does not hold up. Never raises: this is already the
    fallback, and a fallback that can fail has nothing under it.
    """
    if language not in language_module.SUPPORTED:
        return subject, body, ""
    template_language = language_module.detect_language(f"{subject}\n{body}")
    # Unclear counts as "the same": better the seller's own words than a
    # translation of something we could not read.
    if not template_language or template_language == language:
        return subject, body, ""

    try:
        result = run_prompt(
            organization=organization,
            prompt="template_translation",
            user_content=f"Subject: {subject}\n\n{body}",
            feature="template_translation",
            subject=person,
            provider=provider,
            language_note=f"Translate into {language_module.SUPPORTED[language]}.",
        )
    except Exception as exc:
        logger.warning("template_translation_failed", error=str(exc)[:200])
        return subject, body, ""

    problems = translation_problems(subject, body, result.output)
    if problems:
        logger.info("template_translation_rejected", problems=problems)
        return subject, body, ""
    translated = result.output
    name = language_module.SUPPORTED[language]
    return translated.subject.strip(), translated.body.strip(), f", translated into {name}"


# --------------------------------------------------------------------------- #
# Pre-launch (PRD section 36)
# --------------------------------------------------------------------------- #

#: Samples the pre-launch panel generates. Enough to see whether the agent
#: understood the audience, few enough that looking before launching costs
#: cents. Section 36 asks for "sample messages", not a dry run of the campaign.
SAMPLE_COUNT = 3


def preview(
    *, campaign: Any, step: Any = None, limit: int = SAMPLE_COUNT, provider: Any = None
) -> list[dict[str, Any]]:
    """Write a few real messages without planning or sending anything.

    Uses the campaign's actual enrolments rather than invented examples: a
    sample built from a fictional prospect tells the customer how the agent
    writes, not whether it has anything to say about *their* list -- and
    having nothing to say is the outcome worth discovering before launch.

    Creates no ``Message`` rows, so previewing twice does not consume a step
    or affect what the scheduler later sends.
    """
    from apps.campaigns.models import Enrollment, EnrollmentStatus

    step = step or campaign.steps.order_by("position").first()
    if step is None:
        return []

    samples: list[dict[str, Any]] = []
    enrollments = (
        Enrollment.all_objects.filter(campaign=campaign, status=EnrollmentStatus.ACTIVE)
        .select_related("person", "person__company", "offer")
        .order_by("pk")[:limit]
    )

    for enrollment in enrollments:
        variant = assignment_for(enrollment=enrollment, step=step)
        subject, body = template_for(step=step, variant=variant)
        if not campaign.personalizes(step):
            samples.append(
                {
                    "to": enrollment.person.email,
                    "subject": subject,
                    "body": body,
                    "personalized": False,
                    "note": "This campaign sends the template as written.",
                    "variant": variant.label if variant else "",
                }
            )
            continue

        written = personalize(
            organization=campaign.organization,
            person=enrollment.person,
            step=step,
            subject=subject,
            body=body,
            offer=enrollment.offer,
            provider=provider,
        )
        samples.append(
            {
                "to": enrollment.person.email,
                "subject": written.subject,
                "body": written.body,
                "personalized": written.personalized,
                "note": written.note,
                "variant": variant.label if variant else "",
            }
        )

    return samples


def assignment_for(*, enrollment: Any, step: Any) -> Any:
    """The variant this enrolment would get. Imported lazily to avoid a cycle."""
    from apps.campaigns import assignment

    return assignment.assign_variant(enrollment=enrollment, step=step)


def template_for(*, step: Any, variant: Any) -> tuple[str, str]:
    from apps.campaigns import assignment

    return assignment.copy_for(step=step, variant=variant)


def estimated_cost_micro_usd(*, campaign: Any) -> int:
    """What personalising this campaign will cost, before it is launched.

    Section 36 requires the pre-launch panel to show an estimated AI cost, and
    this is the number it shows. Computed from one representative message
    rather than by pricing all four hundred: the material for each is a
    different length, but the variance is small next to the decision the
    number informs, which is "is this cents or is it tens of dollars".

    Returns zero when nothing will be personalised, which is the honest answer
    rather than a floor.
    """
    from apps.ai.runner import estimate_cost_micro_usd
    from apps.campaigns.models import Enrollment, EnrollmentStatus
    from apps.intelligence.research_agents import build_seller_context

    steps = [step for step in campaign.steps.order_by("position") if campaign.personalizes(step)]
    if not steps:
        return 0

    active = Enrollment.all_objects.filter(
        campaign=campaign, status=EnrollmentStatus.ACTIVE
    ).count()
    if not active:
        return 0

    sample = (
        Enrollment.all_objects.filter(campaign=campaign, status=EnrollmentStatus.ACTIVE)
        .select_related("person", "person__company", "offer")
        .order_by("pk")
        .first()
    )
    step = steps[0]
    variant = assignment_for(enrollment=sample, step=step)
    subject, body = template_for(step=step, variant=variant)
    material = build_material(
        person=sample.person, company=sample.person.company, offer=sample.offer
    )
    user_content = "\n\n".join([material, build_template_context(subject=subject, body=body)])

    per_message = estimate_cost_micro_usd(
        prompt="message_personalization",
        user_content=user_content,
        cacheable_context=build_seller_context(organization=campaign.organization),
        expected_output_tokens=600,
    )
    return per_message * active * len(steps)


__all__ = [
    "FALSE_FAMILIARITY",
    "NAMED_GREETING",
    "SAMPLE_COUNT",
    "TELLS",
    "Personalized",
    "Verdict",
    "assemble",
    "build_material",
    "build_template_context",
    "estimated_cost_micro_usd",
    "personalize",
    "preview",
    "strip_salutation",
    "verify",
]
