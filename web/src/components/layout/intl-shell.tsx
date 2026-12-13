import { NextIntlClientProvider } from "next-intl";
import { getLocale, getMessages } from "next-intl/server";

import { HtmlLang } from "@/components/layout/html-lang";

/**
 * Gives the signed-in app, onboarding and sign-in pages their language.
 *
 * Deliberately not in the root layout. Reading the language cookie makes a
 * page render per request, and the public pages must stay prerendered so
 * search engines get them instantly. They are English-only for now, so they
 * have no use for it.
 */
export async function IntlShell({ children }: { children: React.ReactNode }) {
  const [locale, messages] = await Promise.all([getLocale(), getMessages()]);
  return (
    <NextIntlClientProvider locale={locale} messages={messages}>
      <HtmlLang />
      {children}
    </NextIntlClientProvider>
  );
}
