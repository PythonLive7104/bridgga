import { getLocale } from "next-intl/server";

import { IntlShell } from "@/components/layout/intl-shell";
import { SiteFooter } from "@/components/marketing/site-footer";
import { SiteHeader } from "@/components/marketing/site-header";
import type { Locale } from "@/i18n/config";

/**
 * Pages reached from an email or a link: a booking page and the unsubscribe
 * page. They have no address per language. Each follows the reader's chosen
 * language, else what their browser asks for, so they render on demand rather
 * than being prerendered like the rest of the public site.
 */
export default async function PublicToolsLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  const locale = (await getLocale()) as Locale;
  return (
    <IntlShell>
      <div className="flex min-h-dvh flex-col">
        <SiteHeader locale={locale} languageLink={false} />
        <main id="main" className="flex-1">
          {children}
        </main>
        <SiteFooter locale={locale} />
      </div>
    </IntlShell>
  );
}
