import { NextIntlClientProvider } from "next-intl";
import { setRequestLocale } from "next-intl/server";

import { PageLanguage } from "@/components/marketing/remember-language";
import { SiteFooter } from "@/components/marketing/site-footer";
import { SiteHeader } from "@/components/marketing/site-header";
import type { Locale } from "@/i18n/config";
import { MARKETING_MESSAGES } from "@/i18n/marketing";

/**
 * The frame around every public page, in one language.
 *
 * `setRequestLocale` is what keeps these pages prerendered: it tells the
 * translation code the language directly, so nothing reads a cookie. Each page
 * calls it too, because a layout and its page render independently.
 *
 * Only the parts of the messages that client components use are sent to the
 * browser.
 */
export function MarketingShell({
  locale,
  children,
}: {
  locale: Locale;
  children: React.ReactNode;
}) {
  setRequestLocale(locale);
  const all = MARKETING_MESSAGES[locale];
  const messages = { walkthrough: all.walkthrough, panels: all.panels, audit: all.audit };

  return (
    <NextIntlClientProvider locale={locale} messages={messages}>
      <PageLanguage locale={locale} />
      <div className="flex min-h-dvh flex-col">
        <SiteHeader locale={locale} />
        <main id="main" className="flex-1">
          {children}
        </main>
        <SiteFooter locale={locale} />
      </div>
    </NextIntlClientProvider>
  );
}
