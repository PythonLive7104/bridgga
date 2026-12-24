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

/**
 * The first language in an `Accept-Language` header that the app offers.
 *
 * For people who have not chosen: a guest on a booking page or an unsubscribe
 * link has no cookie, and their browser has already said what they read. It is
 * the same rule the API uses, so the page and the answers it fetches agree.
 */
export function negotiateLocale(header: string | null | undefined): Locale | undefined {
  for (const part of (header ?? "").split(",")) {
    const code = part.split(";")[0]?.trim().toLowerCase().split("-")[0];
    if (isLocale(code)) return code;
  }
  return undefined;
}

export function isLocale(value: string | undefined | null): value is Locale {
  return !!value && (LOCALES as readonly string[]).includes(value);
}

export const LOCALE_NAMES: Record<Locale, string> = {
  en: "English",
  fr: "Français",
};
