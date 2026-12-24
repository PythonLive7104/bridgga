import { cookies, headers } from "next/headers";
import { getRequestConfig } from "next-intl/server";

import { DEFAULT_LOCALE, LOCALE_COOKIE, isLocale, negotiateLocale } from "./config";

/**
 * Two ways a page gets its language.
 *
 * The public marketing site has an address per language (`/pricing`,
 * `/fr/pricing`), so a page there names its own language with
 * `setRequestLocale`. That is what lets it stay prerendered: reading a cookie
 * would make every visit render on demand, and search engines would lose the
 * instant static page. It is served the marketing messages only.
 *
 * The signed-in app, onboarding and sign-in have one address per screen and are
 * never indexed, so they take the language from a cookie and get the app
 * messages.
 */
export default getRequestConfig(async ({ requestLocale }) => {
  const named = await requestLocale;
  if (isLocale(named)) {
    return {
      locale: named,
      messages: (await import(`../../messages/marketing.${named}.json`)).default,
    };
  }

  const stored = (await cookies()).get(LOCALE_COOKIE)?.value;
  // A chosen language wins; otherwise what the browser asks for; otherwise English.
  const locale = isLocale(stored)
    ? stored
    : (negotiateLocale((await headers()).get("accept-language")) ?? DEFAULT_LOCALE);
  return {
    locale,
    messages: (await import(`../../messages/${locale}.json`)).default,
  };
});
