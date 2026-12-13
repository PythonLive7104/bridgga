import type { Metadata } from "next";
import { NextIntlClientProvider } from "next-intl";
import { getLocale, getMessages } from "next-intl/server";

import { HtmlLang } from "@/components/layout/html-lang";
import { AppSidebar } from "@/components/layout/app-sidebar";
import { AppTopbar } from "@/components/layout/app-topbar";

/** The product is behind a sign-in: nothing here belongs in a search index. */
export const metadata: Metadata = { robots: { index: false, follow: false } };

export default async function AppLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  const [locale, messages] = await Promise.all([getLocale(), getMessages()]);
  return (
    <NextIntlClientProvider locale={locale} messages={messages}>
      <HtmlLang />
      <div className="flex h-dvh overflow-hidden">
        <div className="hidden lg:block">
          <AppSidebar />
        </div>
        <div className="flex min-w-0 flex-1 flex-col">
          <AppTopbar />
          <main id="main" className="flex-1 overflow-y-auto bg-bg p-4 sm:p-6">
            {children}
          </main>
        </div>
      </div>
    </NextIntlClientProvider>
  );
}
