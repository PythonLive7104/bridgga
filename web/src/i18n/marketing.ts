import { createTranslator } from "next-intl";

import enMessages from "../../messages/marketing.en.json";
import frMessages from "../../messages/marketing.fr.json";

import type { Locale } from "./config";

/**
 * The public site's language helpers.
 *
 * The site has an address per language: English at the root, French under
 * `/fr`. Everything here works from an explicit locale rather than a cookie,
 * so the pages stay prerendered.
 */
export const MARKETING_MESSAGES = { en: enMessages, fr: frMessages } as const;

/** A translator for code that runs outside a component, such as page metadata. */
export function marketingTranslator(locale: Locale) {
  return createTranslator({ locale, messages: MARKETING_MESSAGES[locale] });
}

/** The address of a public page in a language. */
export function localePath(locale: Locale, path: string): string {
  if (locale === "en") return path;
  return path === "/" ? "/fr" : `/fr${path}`;
}

/** Canonical address plus the alternates search engines use to pair the languages. */
export function pageAlternates(locale: Locale, path: string) {
  return {
    canonical: localePath(locale, path),
    languages: {
      en: localePath("en", path),
      fr: localePath("fr", path),
      "x-default": localePath("en", path),
    },
  };
}
