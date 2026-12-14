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
