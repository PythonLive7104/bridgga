# Translating what the server writes

The web app translates its own screens with `web/messages/{en,fr}.json`. Text
the **API** writes (metric notes, advisor findings, default stage names) is
translated with Django's gettext, from `backend/locale/fr/LC_MESSAGES/django.po`.

## Which language the API uses

`apps/common/locale.py` picks it for every request: the `bridgga_locale` cookie
(what the reader is looking at), then the signed-in user's saved language, then
`Accept-Language`, then English. Background jobs have no reader, so anything
they write is stored in English.

## Adding a string

1. Mark it: `_("...")` (`gettext`) inside a function, `gettext_lazy` for a
   module-level constant, `ngettext` for anything with a number in it. Never an
   f-string: use `%(name)s` and `% {...}` so the translator can reorder words.
2. Add the French to the `.po` file (an entry with `msgid` and `msgstr`).
3. Compile: `python scripts/compile_messages.py` (no GNU gettext needed).
4. Add the module to `TRANSLATED_MODULES` in `tests/test_locale.py`. That test
   fails for any marked string with no French entry.

## Sentences raised from services

A service raises `RevenueError("A deal needs an agreed amount.")` and a view
returns it; neither knows the reader's language. `apps/common/renderers.py`
translates, on the way out, any JSON string that is *exactly* a sentence in the
catalogue. So a fixed sentence needs only its French entry in the `.po` file,
not a code change. `tests/test_locale.py` (`ERROR_MODULES`) fails when a
sentence raised in those modules has no entry. Single words ("Meeting") are
never swapped: they are far likelier to be a customer's own data.

A sentence with a number or a name in it still needs `ngettext` / `%(name)s`
at its source, because the renderer only matches whole fixed sentences.

Entries that exist only for the renderer have no `_()` in the code, so GNU
`makemessages` would mark them obsolete. This project does not run it; keep
adding to the `.po` by hand.

## Rules that have bitten before

- **Stored text keeps the language it was written in** (the renderer still
  translates stored *fixed* sentences, such as old DNS-check findings, at read
  time). A saved advisor report
  includes the language in its cache key, so switching language re-makes it.
  Notifications and score explanations are not stored as wording: they are
  built when read, in the reader's language. AI-written content is stored text,
  so it stays in the language it was written in.
- **The AI rewording of the advisor writes English**, so it is skipped when the
  reader is not using English and the hand-written advice is shown instead.
- Default stage and pipeline names are translated only while they are still
  exactly the seeded English text; anything the customer renamed is left alone
  (`apps/pipeline/names.py`).
