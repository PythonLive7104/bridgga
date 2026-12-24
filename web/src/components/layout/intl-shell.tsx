import { NextIntlClientProvider } from "next-intl";
import { getLocale, getMessages } from "next-intl/server";

import { HtmlLang } from "@/components/layout/html-lang";

/**
 * Gives the signed-in app, onboarding, sign-in and email-link pages their
 * language.
 *
 * Deliberately not in the root layout. Reading the language cookie makes a
 * page render per request, and the public site must stay prerendered so search
 * engines get it instantly. It takes its language from its address instead.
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
