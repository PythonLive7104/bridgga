"""The API answers in the language the reader is looking at.

Server-written text (metric notes, advisor findings, notification wording) is
translated with Django's gettext. These tests pin the three things that can
silently go wrong: which language is picked, that the compiled catalogue is
current, and that text actually changes.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from django.test import RequestFactory
from django.utils import translation

from apps.common.locale import UserLocaleMiddleware, resolve_language

LOCALE = Path(__file__).resolve().parent.parent / "locale"


def _request(
    *, cookie: str | None = None, accept: str | None = None, user_locale: str | None = None
):
    request = RequestFactory().get("/")
    if cookie:
        request.COOKIES["bridgga_locale"] = cookie
    if accept:
        request.META["HTTP_ACCEPT_LANGUAGE"] = accept
    if user_locale:

        class _User:
            is_authenticated = True
            locale = user_locale

        request.user = _User()  # type: ignore[assignment]
    return request


def test_cookie_wins_over_account_and_browser() -> None:
    request = _request(cookie="fr", accept="en-US,en;q=0.9", user_locale="en")
    assert resolve_language(request) == "fr"


def test_account_language_used_without_a_cookie() -> None:
    assert resolve_language(_request(user_locale="fr", accept="en")) == "fr"


def test_browser_language_used_when_nothing_else_is_known() -> None:
    assert resolve_language(_request(accept="fr-CA,fr;q=0.9,en;q=0.5")) == "fr"


def test_unsupported_language_falls_back_to_english() -> None:
    assert resolve_language(_request(cookie="de", accept="de-DE")) == "en"


def test_middleware_activates_and_then_releases_the_language() -> None:
    seen: list[str] = []

    def view(request):
        seen.append(translation.get_language())
        from django.http import HttpResponse

        return HttpResponse("ok")

    response = UserLocaleMiddleware(view)(_request(cookie="fr"))
    assert seen == ["fr"]
    assert response.headers["Content-Language"] == "fr"


@pytest.mark.parametrize("po", sorted(LOCALE.glob("*/LC_MESSAGES/django.po")))
def test_compiled_catalogue_is_not_older_than_its_source(po: Path) -> None:
    mo = po.with_suffix(".mo")
    assert mo.exists(), f"{mo} is missing - run python scripts/compile_messages.py"
    assert mo.stat().st_mtime >= po.stat().st_mtime - 1, (
        f"{mo.name} is older than {po.name} - run python scripts/compile_messages.py"
    )


def test_a_metric_note_is_translated() -> None:
    from apps.analytics.metrics import NO_VISITOR_DATA

    with translation.override("en"):
        english = str(NO_VISITOR_DATA)
    with translation.override("fr"):
        french = str(NO_VISITOR_DATA)
    assert english.startswith("Bridgga does not handle")
    assert french.startswith("Bridgga ne traite pas")


def test_a_plural_note_agrees_with_its_number() -> None:
    from django.utils.translation import ngettext

    with translation.override("fr"):
        one = ngettext(
            "%(count)d reply has not been classified.",
            "%(count)d replies have not been classified.",
            1,
        )
        many = ngettext(
            "%(count)d reply has not been classified.",
            "%(count)d replies have not been classified.",
            3,
        )
    assert "n'a pas" in one
    assert "n'ont pas" in many


# --- Completeness ---------------------------------------------------------
#
# Marking a string for translation is only half the job: a string with no entry
# in the catalogue falls back to English and nobody notices. For every module
# that has been translated, each marked string must have a French entry.

TRANSLATED_MODULES = [
    "apps/analytics/metrics.py",
    "apps/analytics/dashboard.py",
    "apps/revenue/attribution.py",
    "apps/advisor/diagnose.py",
    "apps/advisor/playbook.py",
    "apps/advisor/agent.py",
    "apps/pipeline/names.py",
    "apps/intelligence/websites.py",
    "apps/pipeline/services.py",
    "apps/campaigns/services.py",
    "apps/revenue/services.py",
    "apps/leads/importing.py",
    "apps/billing/spend.py",
    "apps/messaging/dns_checks.py",
    "apps/notifications/messages.py",
    "apps/leads/scoring.py",
    "apps/intelligence/audit_checks.py",
]

_MARKERS = {"_", "gettext", "gettext_lazy"}
_PLURAL_MARKERS = {"ngettext", "ngettext_lazy"}


def _marked_strings(path: Path) -> tuple[set[str], set[tuple[str, str]]]:
    import ast

    singular: set[str] = set()
    plural: set[tuple[str, str]] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
        args = [
            a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)
        ]
        if name in _MARKERS and args:
            singular.add(args[0])
        elif name in _PLURAL_MARKERS and len(args) >= 2:
            plural.add((args[0], args[1]))
    return singular, plural


def _catalogue() -> dict[str, str]:
    import sys

    sys.path.insert(0, str(LOCALE.parent / "scripts"))
    from compile_messages import parse_po

    return parse_po((LOCALE / "fr/LC_MESSAGES/django.po").read_text(encoding="utf-8"))


@pytest.mark.parametrize("module", TRANSLATED_MODULES)
def test_every_marked_string_has_a_french_entry(module: str) -> None:
    root = LOCALE.parent
    singular, plural = _marked_strings(root / module)
    catalogue = _catalogue()
    missing = sorted(s for s in singular if s not in catalogue)
    missing += sorted(f"{a} || {b}" for a, b in plural if f"{a}\0{b}" not in catalogue)
    assert not missing, "No French entry for:\n  " + "\n  ".join(m[:110] for m in missing)


# --- Sentences raised from services -----------------------------------------
#
# A service raises ``RevenueError("A deal needs an agreed amount.")`` and a view
# returns it; neither knows the reader's language. ``LocalisedJSONRenderer``
# translates any response string that is exactly a catalogue sentence, so what
# has to be true is that the sentence *is* in the catalogue.

ERROR_MODULES = [
    "apps/api/v1/views.py",
    "apps/api/v1/serializers.py",
    "apps/organizations/services.py",
    "apps/billing/payments.py",
    "apps/pipeline/services.py",
    "apps/revenue/services.py",
    "apps/datarights/deletion.py",
    "apps/intelligence/websites.py",
    "apps/leads/importing.py",
    "apps/messaging/oauth.py",
    "apps/meetings/providers.py",
    "apps/meetings/services.py",
    "apps/campaigns/services.py",
]

#: Sentences aimed at a developer, not at a person using the product.
DEVELOPER_FACING = {
    "No country profiles are seeded. Run `manage.py seed_countries` first.",
    'Send {"preferences": [{kind, in_app, email}, ...]}.',
}


def _raised_sentences(path: Path) -> set[str]:
    import ast

    found: set[str] = set()
    suffixes = ("Error", "Denied", "NotFound", "Exception")
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        candidates: list[ast.expr] = []
        if isinstance(node, ast.Call):
            name = (
                node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
            )
            if name.endswith(suffixes):
                candidates = list(node.args)
        elif isinstance(node, ast.Dict):
            candidates = [
                v
                for k, v in zip(node.keys, node.values, strict=False)
                if isinstance(k, ast.Constant) and k.value in {"detail", "error", "message"}
            ]
        for value in candidates:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                if len(value.value) > 10 and " " in value.value:
                    found.add(value.value)
    return found


@pytest.mark.parametrize("module", ERROR_MODULES)
def test_every_raised_sentence_has_a_french_entry(module: str) -> None:
    catalogue = _catalogue()
    missing = sorted(
        s
        for s in _raised_sentences(LOCALE.parent / module) - DEVELOPER_FACING
        if s not in catalogue
    )
    assert not missing, "No French entry for:" + "".join(f"\n  {m[:110]}" for m in missing)


def test_the_renderer_translates_known_sentences_and_leaves_data_alone() -> None:
    from apps.common.renderers import localise

    with translation.override("fr"):
        out = localise(
            {
                "detail": "You cannot remove yourself.",
                "title": "Meeting",
                "name": "Proposal for Acme and a long note nobody translated",
                "nested": ["You cannot remove yourself."],
            }
        )
    assert out["detail"] == "Vous ne pouvez pas vous retirer vous-même."
    assert out["nested"] == ["Vous ne pouvez pas vous retirer vous-même."]
    assert out["title"] == "Meeting"
    assert out["name"].startswith("Proposal for Acme")

    with translation.override("en"):
        assert localise({"detail": "You cannot remove yourself."})["detail"] == (
            "You cannot remove yourself."
        )


# --- Notifications are stored as a code plus values --------------------------


@pytest.mark.django_db
def test_a_notification_reads_in_the_readers_language() -> None:
    from apps.notifications.messages import for_row, render

    assert render("campaign.paused", {"name": "Spring", "reason": ""}, language="fr") == (
        "Campagne en pause : Spring",
        "Mise en pause par une personne.",
    )
    assert render("reply.replied", {"who": "", "body": "Ok"}, language="fr")[0] == (
        "Un prospect a répondu"
    )
    assert (
        render("billing.failed", {"reason": "", "grace": "2026-03-05T10:00:00"}, language="en")[1]
        == "The card was declined. Update your payment method before 05 March."
    )
    assert "5 mars" in render("billing.failed", {"grace": "2026-03-05"}, language="fr")[1]

    class Old:  # a row written before codes existed
        code, params, title, body = "", {}, "Old title", "Old body"

    assert for_row(Old, language="fr") == ("Old title", "Old body")
    assert render("no.such.code", {}) is None


def test_score_sentences_are_built_in_the_readers_language() -> None:
    from django.utils import translation

    from apps.leads import scoring

    result = scoring.ScoreResult(
        score=10, band="low", confidence=10, coverage=0.1, components=[], weights={}
    )
    assert result.reason() == "Nothing assessed so far supports contacting this company."
    with translation.override("fr"):
        assert result.reason().startswith("Rien de ce qui a été évalué")
        assert result.recommendation_text() == "Faible opportunité"
    assert result.recommendation == "Low opportunity"


def test_the_website_audit_findings_read_in_french() -> None:
    from django.utils import translation

    from apps.intelligence import audit_checks

    facts = audit_checks.measure(
        "<html><head></head><body><p>Hello</p></body></html>", url="https://x.example/"
    )
    english = {check.id: check.detail for check in audit_checks.run_checks(facts)}
    with translation.override("fr"):
        french = {check.id: check for check in audit_checks.run_checks(facts)}
    assert english["viewport"] == "No viewport meta tag."
    assert french["viewport"].detail == "Aucune balise meta viewport."
    assert french["viewport"].fix.startswith("Ajoutez une balise meta viewport")
    assert french["pricing_published"].detail == "Aucun prix sur cette page."
