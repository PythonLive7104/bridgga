"use client";

import * as React from "react";

import { LOCALE_COOKIE, type Locale } from "@/i18n/config";

/**
 * Sets the page language and carries it into the product.
 *
 * Somebody who read the French site and then presses "Find my customers"
 * should land on a French sign-up page. The signed-in app reads its language
 * from this cookie, so a French page sets it. An English page does not touch
 * it: a reader who chose French in the app and followed a link to the English
 * site has not asked to change.
 */
export function PageLanguage({ locale }: { locale: Locale }) {
  React.useEffect(() => {
    document.documentElement.lang = locale;
    if (locale !== "en") {
      document.cookie = `${LOCALE_COOKIE}=${locale}; path=/; max-age=31536000; samesite=lax`;
    }
  }, [locale]);
  return null;
}
