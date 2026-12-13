import { cookies } from "next/headers";
import { getRequestConfig } from "next-intl/server";

import { DEFAULT_LOCALE, LOCALE_COOKIE, isLocale } from "./config";

/**
 * The language comes from a cookie, not the URL.
 *
 * The signed-in app has one address per screen and is never indexed, so a
 * language prefix would add routes and redirects and buy nothing. The public
 * site, which search engines do read, is a separate matter and stays English
 * until it gets its own addresses.
 */
export default getRequestConfig(async () => {
  const stored = (await cookies()).get(LOCALE_COOKIE)?.value;
  const locale = isLocale(stored) ? stored : DEFAULT_LOCALE;
  return {
    locale,
    messages: (await import(`../../messages/${locale}.json`)).default,
  };
});
