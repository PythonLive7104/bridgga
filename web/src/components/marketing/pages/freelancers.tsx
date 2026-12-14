import type { Metadata } from "next";
import { useTranslations } from "next-intl";
import Link from "next/link";

import { JsonLd, breadcrumbSchema, faqSchema } from "@/components/marketing/json-ld";
import { Section, SectionHeading } from "@/components/marketing/section";
import type { Locale } from "@/i18n/config";
import { localePath, marketingTranslator, pageAlternates } from "@/i18n/marketing";
import { withSocial } from "@/lib/seo";
import { SITE_NAME, SITE_URL } from "@/lib/site";

export function freelancersMetadata(locale: Locale): Metadata {
  const t = marketingTranslator(locale);
  const path = localePath(locale, "/freelancers");
  return withSocial({
    title: t("freelancers.title"),
    description: t("freelancers.description"),
    alternates: pageAlternates(locale, "/freelancers"),
    openGraph: {
      title: `${t("freelancers.title")} | ${SITE_NAME}`,
      description: t("freelancers.description"),
      url: path,
      locale,
    },
  });
}

const STEPS = [1, 2, 3, 4, 5, 6] as const;
const WONT = [1, 2, 3, 4, 5] as const;
const FAQ = [1, 2, 3, 4, 5, 6] as const;

export function FreelancersPage({ locale }: { locale: Locale }) {
  const t = useTranslations("freelancers");
  const th = useTranslations("site");
  const url = `${SITE_URL}${localePath(locale, "/freelancers")}`;
  const faq = FAQ.map((n) => ({ question: t(`q${n}`), answer: t(`a${n}`) }));

  return (
    <>
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@graph": [
            breadcrumbSchema([
              { name: th("home"), url: `${SITE_URL}${localePath(locale, "/")}` },
              { name: t("eyebrow"), url },
            ]),
            {
              "@type": "WebPage",
              name: t("title"),
              description: t("description"),
              url,
              inLanguage: locale,
            },
            faqSchema(faq),
          ],
        }}
      />

      <Section>
        <SectionHeading level={1} eyebrow={t("eyebrow")} title={t("title")} />
        <p className="mx-auto mt-6 max-w-2xl text-center text-lg text-fg-muted">
          {t("lead")}
        </p>
        <div className="mt-8 flex flex-col items-center justify-center gap-3 sm:flex-row">
          <Link
            href="/auth/signup"
            className="inline-flex h-12 items-center justify-center rounded-[var(--radius-control)] bg-accent px-7 text-base font-medium text-accent-fg transition-colors hover:bg-accent-hover"
          >
            {t("startFree")}
          </Link>
          <Link
            href={localePath(locale, "/pricing")}
            className="inline-flex h-12 items-center justify-center rounded-[var(--radius-control)] border border-border bg-surface px-7 text-base font-medium text-fg transition-colors hover:border-border-strong"
          >
            {t("seePricing")}
          </Link>
        </div>
      </Section>

      <Section tone="subtle" aria-labelledby="how-heading">
        <SectionHeading title={t("howHeading")} />
        <ol
          id="how-heading"
          className="mx-auto mt-12 grid max-w-4xl gap-4 sm:grid-cols-2"
        >
          {STEPS.map((n) => (
            <li
              key={n}
              className="rounded-[var(--radius-card)] border border-border bg-surface p-6"
            >
              <p className="text-sm font-medium text-accent">{t("step", { number: n })}</p>
              <h3 className="mt-1 text-lg font-semibold text-fg">{t(`st${n}`)}</h3>
              <p className="mt-2 text-sm text-fg-muted">{t(`sb${n}`)}</p>
            </li>
          ))}
        </ol>
      </Section>

      <Section aria-labelledby="wont-heading">
        <SectionHeading title={t("wontHeading")} />
        <ul id="wont-heading" className="mx-auto mt-10 max-w-2xl space-y-3">
          {WONT.map((n) => (
            <li
              key={n}
              className="rounded-[var(--radius-card)] border border-border bg-surface px-5 py-4 text-fg-muted"
            >
              {t(`w${n}`)}
            </li>
          ))}
        </ul>
      </Section>

      <Section tone="subtle" aria-labelledby="faq-heading">
        <SectionHeading title={t("faqHeading")} />
        <dl id="faq-heading" className="mx-auto mt-10 max-w-2xl space-y-6">
          {faq.map((item) => (
            <div key={item.question}>
              <dt className="font-medium text-fg">{item.question}</dt>
              <dd className="mt-1 text-fg-muted">{item.answer}</dd>
            </div>
          ))}
        </dl>
      </Section>
    </>
  );
}
