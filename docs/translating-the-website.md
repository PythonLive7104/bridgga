# Translating the public website

The public site has an address per language: English at the root (`/pricing`)
and French under `/fr` (`/fr/pricing`). Both are prerendered; nothing reads a
cookie.

## How it fits together

- **Text** lives in `web/messages/marketing.en.json` and `marketing.fr.json`.
  A key missing from one language fails `npm run typecheck`
  (`src/i18n/parity.ts`).
- **Pages** are written once, in `web/src/components/marketing/pages/`, and take
  a `locale`. `app/(marketing)/` serves English and `app/fr/` serves French; each
  route file only names its language.
- Each route file and each layout calls `setRequestLocale`. That is what keeps
  the page prerendered. Check `npm run build` shows `○` (static) beside every
  public page, English and French.
- The header and footer take an explicit `locale` so the booking and
  unsubscribe pages (`app/(public)/`, which choose their own language) can share
  them.
- A French page sets the `bridgga_locale` cookie, so someone who read the French
  site lands on a French sign-up page. An English page leaves the cookie alone.
- Search engines are told about the pairing with `hreflang` alternates on every
  page and in the sitemap.

## Adding a page

1. Add its text to both `marketing.*.json`.
2. Write the page in `components/marketing/pages/`, with a `...Metadata(locale)`
   function using `pageAlternates`.
3. Add a route file under `app/(marketing)/` and one under `app/fr/`.
4. Add it to `PUBLIC_PAGES` in `lib/site.ts` so the sitemap lists both languages.

## Legal pages

The French privacy policy, terms and acceptable-use text are translations for
convenience, and each says the English version prevails. They have not been
reviewed by a lawyer or a native speaker. Do that before relying on them.

## Pages with no per-language address

The booking page and the unsubscribe page (`app/(public)/`) are reached from a
link in an email, by someone with no account. They render on demand and take
their language from the `bridgga_locale` cookie if there is one, otherwise from
the browser's `Accept-Language`, otherwise English. The same rule now applies to
the whole app (`src/i18n/request.ts`), and it is the rule the API uses, so a page
and the answers it fetches agree.

## The 404 page

One prerendered page serves every missing address, so it starts in English and
switches in the browser: French under `/fr`, else the chosen language, else the
browser's. Its words are in `components/layout/not-found-content.tsx`, not in
`messages/`.
