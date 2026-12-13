/**
 * Languages the signed-in app is available in (PRD section 3003: English
 * first, then French). Arabic is configured on the server but has no
 * translations yet, so it is not offered.
 */
export const LOCALES = ["en", "fr"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "en";

/** Read on the server for every request. Written by the language switcher. */
export const LOCALE_COOKIE = "bridgga_locale";

export function isLocale(value: string | undefined | null): value is Locale {
  return !!value && (LOCALES as readonly string[]).includes(value);
}

export const LOCALE_NAMES: Record<Locale, string> = {
  en: "English",
  fr: "Français",
};
