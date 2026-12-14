import { useLocale, useTranslations } from "next-intl";
import * as React from "react";

import { CONTACT_EMAIL, LEGAL_ADDRESS, LEGAL_ENTITY, SITE_NAME } from "@/lib/site";

/** The same long-form layout for every policy page. */
export function LegalPage({
  title,
  updated,
  intro,
  children,
}: {
  title: string;
  /** ISO date the text was last changed. Shown, so readers know how old it is. */
  updated: string;
  intro: string;
  children: React.ReactNode;
}) {
  const t = useTranslations("legal");
  const locale = useLocale();
  return (
    <article className="mx-auto max-w-3xl px-4 py-16 sm:py-24">
      <header className="mb-10 border-b border-border pb-8">
        <h1 className="text-headline text-fg">{title}</h1>
        <p className="mt-3 text-sm text-fg-subtle">
          {t("lastUpdated")}{" "}
          <time dateTime={updated}>
            {new Date(updated).toLocaleDateString(locale === "fr" ? "fr-FR" : "en-GB", {
              day: "numeric",
              month: "long",
              year: "numeric",
            })}
          </time>
        </p>
        <p className="mt-5 text-fg-muted">{intro}</p>
        {/* A translation is a convenience. The English text is the one that
            binds, and a reader should be told that on the page, not in a footnote. */}
        {locale !== "en" ? (
          <p className="mt-4 rounded-lg border border-border bg-bg-subtle px-3 py-2 text-sm text-fg-muted">
            {t("notice")}
          </p>
        ) : null}
      </header>
      <div className="space-y-8 text-[0.97rem] leading-7 text-fg-muted">{children}</div>
      <footer className="mt-12 border-t border-border pt-6 text-sm text-fg-subtle">
        <p className="font-medium text-fg-muted">{LEGAL_ENTITY || SITE_NAME}</p>
        {LEGAL_ADDRESS ? <p>{LEGAL_ADDRESS}</p> : null}
        {CONTACT_EMAIL ? (
          <p>
            <a className="text-accent hover:underline" href={`mailto:${CONTACT_EMAIL}`}>
              {CONTACT_EMAIL}
            </a>
          </p>
        ) : null}
      </footer>
    </article>
  );
}

export function Clause({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h2 className="mb-2 text-lg font-semibold text-fg">{title}</h2>
      <div className="space-y-3">{children}</div>
    </section>
  );
}
