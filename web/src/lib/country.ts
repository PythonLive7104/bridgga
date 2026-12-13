/** A country's name in the reader's language, from its ISO code. */
export function countryName(code: string, locale: string, fallback: string): string {
  try {
    return new Intl.DisplayNames([locale], { type: "region" }).of(code) ?? fallback;
  } catch {
    return fallback;
  }
}
