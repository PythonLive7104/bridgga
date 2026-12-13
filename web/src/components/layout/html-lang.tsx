"use client";

import { useLocale } from "next-intl";
import * as React from "react";

/** The root layout is shared with the English-only public site, so the app sets the page language itself. */
export function HtmlLang() {
  const locale = useLocale();
  React.useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);
  return null;
}
