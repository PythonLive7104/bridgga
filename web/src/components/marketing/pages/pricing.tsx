import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import Link from "next/link";

import { JsonLd, breadcrumbSchema, faqSchema } from "@/components/marketing/json-ld";
import { linkTo } from "@/components/marketing/pages/rich";
import { Section, SectionHeading } from "@/components/marketing/section";
import type { Locale } from "@/i18n/config";
import { localePath, marketingTranslator, pageAlternates } from "@/i18n/marketing";
import { withSocial } from "@/lib/seo";
import { SITE_NAME, SITE_URL } from "@/lib/site";

export function pricingMetadata(locale: Locale): Metadata {
  const t = marketingTranslator(locale);
  return withSocial({
    title: t("pricing.metaTitle"),
    description: t("pricing.metaDescription"),
    alternates: pageAlternates(locale, "/pricing"),
  });
}

interface Plan {
  tier: string;
  name: string;
  description: string;
  monthly_price_minor: number;
  currency: string;
  max_seats: number | null;
  max_workspaces: number | null;
  max_websites: number | null;
  max_prospects_per_month: number | null;
  need_searches_per_month: number;
}

/** The plans are the ones billing really charges. Names and descriptions come back in the page's language. */
async function loadPlans(locale: Locale): Promise<Plan[] | null> {
  const base =
    process.env.API_PROXY_URL ??
    process.env.NEXT_PUBLIC_API_URL ??
    "http://localhost:8000";
  try {
    const response = await fetch(`${base}/api/v1/public/plans`, {
      headers: { "Accept-Language": locale },
      next: { revalidate: 300 },
    });
    if (!response.ok) return null;
    return ((await response.json()) as { plans: Plan[] }).plans;
  } catch {
    return null;
  }
}

const FAQ_KEYS = [1, 2, 3, 4, 5] as const;

export async function PricingPage({ locale }: { locale: Locale }) {
  const plans = await loadPlans(locale);
  const t = await getTranslations({ locale, namespace: "pricing" });
  const tHome = await getTranslations({ locale, namespace: "site" });
  const formatLocale = locale === "fr" ? "fr-FR" : "en-US";

  const price = (plan: Plan): string =>
    plan.monthly_price_minor === 0
      ? t("free")
      : new Intl.NumberFormat(formatLocale, {
          style: "currency",
          currency: plan.currency,
          maximumFractionDigits: 0,
        }).format(plan.monthly_price_minor / 100);

  /** "Unlimited" when the plan has no cap, otherwise the number with a correctly pluralised noun. */
  const limit = (
    value: number | null,
    key: "prospects" | "seats" | "workspaces" | "websites",
  ) =>
    value === null
      ? t(`unlimited${key.charAt(0).toUpperCase()}${key.slice(1)}`)
      : t(key, { count: value });

  /** Plan names come from billing. "Free" is the one that is a plain word to translate. */
  const planName = (plan: Plan) => (plan.tier === "free" ? t("planFree") : plan.name);

  const faq = FAQ_KEYS.map((n) => ({ q: t(`q${n}`), a: t(`a${n}`) }));
  const url = `${SITE_URL}${localePath(locale, "/pricing")}`;

  return (
    <>
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@graph": [
            breadcrumbSchema([
              { name: tHome("home"), url: `${SITE_URL}${localePath(locale, "/")}` },
              { name: t("eyebrow"), url },
            ]),
            faqSchema(faq.map((item) => ({ question: item.q, answer: item.a }))),
            // Offers are the plans the billing system really charges, read from
            // the same endpoint as the cards below, so a price change cannot
            // leave the markup saying something the page does not.
            ...(plans
              ? [
                  {
                    "@type": "SoftwareApplication",
                    name: SITE_NAME,
                    applicationCategory: "BusinessApplication",
                    operatingSystem: "Web",
                    offers: plans.map((plan) => ({
                      "@type": "Offer",
                      name: plan.name,
                      description: plan.description,
                      price: (plan.monthly_price_minor / 100).toFixed(2),
                      priceCurrency: plan.currency,
                      url,
                    })),
                  },
                ]
              : []),
          ],
        }}
      />
      <Section>
        <SectionHeading
          level={1}
          eyebrow={t("eyebrow")}
          title={t("title")}
          description={t("description")}
        />

        {plans === null ? (
          <p
            role="status"
            className="mx-auto mt-12 max-w-xl rounded-[var(--radius-card)] border border-border bg-bg-subtle p-6 text-center text-fg-muted"
          >
            {t.rich("loadFailed", { link: linkTo("/auth/signup") })}
          </p>
        ) : (
          <ul className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {plans.map((plan) => (
              <li
                key={plan.tier}
                className="flex flex-col rounded-[var(--radius-card)] border border-border bg-surface p-6"
              >
                <h3 className="text-lg font-semibold text-fg">{planName(plan)}</h3>
                <p className="mt-1 text-sm text-fg-muted">{plan.description}</p>
                <p className="mt-5 text-3xl font-semibold tracking-tight text-fg">
                  {price(plan)}
                  {plan.monthly_price_minor > 0 ? (
                    <span className="text-sm font-normal text-fg-subtle">
                      {t("perMonth")}
                    </span>
                  ) : null}
                </p>
                <ul className="mt-5 space-y-2 text-sm text-fg-muted">
                  <li>{limit(plan.max_prospects_per_month, "prospects")}</li>
                  <li>{limit(plan.max_seats, "seats")}</li>
                  <li>{limit(plan.max_workspaces, "workspaces")}</li>
                  <li>{limit(plan.max_websites, "websites")}</li>
                  {plan.need_searches_per_month ? (
                    <li>{t("needSearches", { count: plan.need_searches_per_month })}</li>
                  ) : null}
                </ul>
                <Link
                  href="/auth/signup"
                  className="mt-6 inline-flex h-10 items-center justify-center rounded-[var(--radius-control)] bg-accent px-4 text-sm font-medium text-accent-fg transition-colors hover:bg-accent-hover"
                >
                  {plan.monthly_price_minor === 0
                    ? t("startFree")
                    : t("choose", { name: planName(plan) })}
                </Link>
              </li>
            ))}
          </ul>
        )}

        <p className="mx-auto mt-8 max-w-2xl text-center text-sm text-fg-subtle">
          {t.rich("enterprise", { link: linkTo(localePath(locale, "/trust")) })}
        </p>
      </Section>

      <Section tone="subtle">
        <SectionHeading title={t("faqHeading")} />
        <dl className="mx-auto mt-10 max-w-2xl space-y-6">
          {faq.map((item) => (
            <div key={item.q}>
              <dt className="font-medium text-fg">{item.q}</dt>
              <dd className="mt-1 text-fg-muted">{item.a}</dd>
            </div>
          ))}
        </dl>
      </Section>
    </>
  );
}
