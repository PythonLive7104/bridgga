"""Which language to write to a prospect in.

The seller writes the template in their own language; the person receiving the
message reads their own. A Senegalese retailer who gets English from a Nigerian
vendor is already a worse lead than one who gets French.

Evidence, strongest first:

1. The language the company's own website declares (``<html lang>``), read from
   the newest page we fetched. They chose it for their customers.
2. The country, but only where one language is overwhelmingly the business
   language. Countries that are genuinely mixed (Belgium, Switzerland, Canada,
   Morocco and Tunisia for business, South Africa, Cameroon) give no answer.
3. Nothing known: the caller writes in the language of the template.

Only languages the checks in ``personalization`` understand are returned. A
language the greeting, the template tells and the salutation stripper know
nothing about would let a mail-merge giveaway through unseen, so a prospect
whose site is in German is written to in the template's language instead.
"""

from __future__ import annotations

from typing import Any

#: code -> name used in the prompt.
SUPPORTED = {"en": "English", "fr": "French", "pt": "Portuguese", "es": "Spanish"}

#: Countries where one supported language is the language of business.
COUNTRY_LANGUAGE = {
    **dict.fromkeys(
        ("FR", "SN", "CI", "BF", "ML", "NE", "TG", "BJ", "GN", "GA", "CG", "CD", "MG", "DZ", "LU"),
        "fr",
    ),
    **dict.fromkeys(("PT", "BR", "AO", "MZ", "CV", "GW", "ST"), "pt"),
    **dict.fromkeys(("ES", "MX", "AR", "CO", "CL", "PE", "EC", "UY", "PY", "BO", "VE"), "es"),
    **dict.fromkeys(
        ("NG", "GH", "KE", "UG", "TZ", "ZM", "ZW", "RW", "US", "GB", "IE", "AU", "NZ", "IN"), "en"
    ),
}


def _from_page(company: Any) -> str:
    """The declared language of the newest fetched page, if we have one."""
    if company is None:
        return ""
    from apps.intelligence.models import WebsiteSnapshot

    row = (
        WebsiteSnapshot.all_objects.filter(company=company)
        .exclude(language="")
        .order_by("-created_at")
        .values_list("language", flat=True)
        .first()
    )
    code = (row or "").replace("_", "-").split("-")[0].strip().lower()
    return code if code in SUPPORTED else ""


def prospect_language(*, person: Any, company: Any = None) -> str:
    """A code from ``SUPPORTED``, or ``""`` when there is no good evidence."""
    company = company or getattr(person, "company", None)
    page = _from_page(company)
    if page:
        return page
    country = (getattr(person, "country", "") or getattr(company, "country", "") or "").upper()
    return COUNTRY_LANGUAGE.get(country, "")


#: The salutation the platform writes. A greeting is not the model's job (see
#: ``assemble``), so each language needs one here.
GREETING = {
    "en": ("Hi {name},", "Hi,"),
    "fr": ("Bonjour {name},", "Bonjour,"),
    "pt": ("Olá {name},", "Olá,"),
    "es": ("Hola {name},", "Hola,"),
}


def greeting(language: str, first_name: str) -> str:
    named, anonymous = GREETING.get(language, GREETING["en"])
    return named.format(name=first_name) if first_name else anonymous


# --------------------------------------------------------------------------- #
# Which language a piece of text is in
# --------------------------------------------------------------------------- #

#: Function words that are common in one language and rare in the others. Not a
#: detector for the world's languages; it only has to tell the four the platform
#: writes in apart, on text of a few sentences.
_WORDS = {
    "en": "the and to of you your for with is are we our that this have can".split(),
    "fr": "le la les des et vous votre pour avec est sont nous notre que ce cette avez".split(),
    "pt": "o os as do da dos das e você para com é são nós nosso que este esta tem".split(),
    "es": "el los las del y usted para con es son nosotros nuestro que este esta tiene".split(),
}


def detect_language(text: str) -> str:
    """The most likely supported language of ``text``, or ``""`` if unclear."""
    import re

    words = re.findall(r"[a-zà-ÿ']+", (text or "").lower())
    if len(words) < 8:
        return ""
    scores = {code: sum(word in vocab for word in words) for code, vocab in _vocab().items()}
    best = max(scores, key=lambda code: scores[code])
    runner_up = sorted(scores.values())[-2]
    # Needs a clear lead, or "unclear" is the honest answer.
    return best if scores[best] >= 3 and scores[best] > runner_up * 1.4 else ""


def _vocab() -> dict[str, frozenset[str]]:
    return {code: frozenset(words) for code, words in _WORDS.items()}
