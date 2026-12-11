import { withSocial } from "@/lib/seo";
import type { Metadata } from "next";
import Link from "next/link";

import { JsonLd, breadcrumbSchema, faqSchema } from "@/components/marketing/json-ld";
import { Section, SectionHeading } from "@/components/marketing/section";
import { SITE_NAME, SITE_URL } from "@/lib/site";

export const metadata: Metadata = withSocial({
  title: "Pricing",
  description:
    "Start free. Paid plans for startups, growing teams and agencies. Prices in US dollars, billed monthly.",
  alternates: { canonical: "/pricing" },
});

/** Fetched at most every five minutes, so a price change shows without a deploy. */
export const revalidate = 300;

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
}

async function loadPlans(): Promise<Plan[] | null> {
  const base =
    process.env.API_PROXY_URL ??
    process.env.NEXT_PUBLIC_API_URL ??
    "http://localhost:8000";
  try {
    const response = await fetch(`${base}/api/v1/public/plans`, {
      next: { revalidate: 300 },
    });
    if (!response.ok) return null;
    return ((await response.json()) as { plans: Plan[] }).plans;
  } catch {
    return null;
  }
}

function price(plan: Plan): string {
  if (plan.monthly_price_minor === 0) return "Free";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: plan.currency,
    maximumFractionDigits: 0,
  }).format(plan.monthly_price_minor / 100);
}

const count = (value: number | null, noun: string) =>
  value === null ? `Unlimited ${noun}` : `${value.toLocaleString("en-US")} ${noun}`;

const FAQ = [
  {
    q: "Can I try it without paying?",
    a: "Yes. The Free plan has no time limit and needs no card. You can also run the free website sales audit with no account.",
  },
  {
    q: "How is it billed?",
    a: "Monthly, in advance, in US dollars. Plans renew until you cancel. Upgrades are prorated for the rest of the period.",
  },
  {
    q: "What if a payment fails?",
    a: "You get a grace period to fix it before the workspace is limited. Your data is not deleted.",
  },
  {
    q: "Do you promise results?",
    a: "No. We help you find better-fit prospects, send relevant messages and see which work turned into revenue. Results depend on your product, market and offer.",
  },
  {
    q: "Can I leave and take my data?",
    a: "Yes. You can export your workspace and delete it from Settings at any time.",
  },
];

export default async function PricingPage() {
  const plans = await loadPlans();

  return (
    <>
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@graph": [
            breadcrumbSchema([
              { name: "Home", url: SITE_URL },
              { name: "Pricing", url: `${SITE_URL}/pricing` },
            ]),
            faqSchema(FAQ.map((item) => ({ question: item.q, answer: item.a }))),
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
                      url: `${SITE_URL}/pricing`,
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
          eyebrow="Pricing"
          title="Start free. Pay when it earns its place."
          description="Prices are in US dollars, billed monthly. Every plan includes evidence-backed prospect scoring and revenue tracking."
        />

        {plans === null ? (
          <p
            role="status"
            className="mx-auto mt-12 max-w-xl rounded-[var(--radius-card)] border border-border bg-bg-subtle p-6 text-center text-fg-muted"
          >
            Plans could not be loaded just now. Please try again in a minute, or{" "}
            <Link href="/auth/signup" className="text-accent hover:underline">
              start free
            </Link>{" "}
            and see them in your account.
          </p>
        ) : (
          <ul className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {plans.map((plan) => (
              <li
                key={plan.tier}
                className="flex flex-col rounded-[var(--radius-card)] border border-border bg-surface p-6"
              >
                <h3 className="text-lg font-semibold text-fg">{plan.name}</h3>
                <p className="mt-1 text-sm text-fg-muted">{plan.description}</p>
                <p className="mt-5 text-3xl font-semibold tracking-tight text-fg">
                  {price(plan)}
                  {plan.monthly_price_minor > 0 ? (
                    <span className="text-sm font-normal text-fg-subtle"> / month</span>
                  ) : null}
                </p>
                <ul className="mt-5 space-y-2 text-sm text-fg-muted">
                  <li>{count(plan.max_prospects_per_month, "prospects a month")}</li>
                  <li>{count(plan.max_seats, "team members")}</li>
                  <li>{count(plan.max_workspaces, "workspaces")}</li>
                  <li>{count(plan.max_websites, "websites per workspace")}</li>
                </ul>
                <Link
                  href="/auth/signup"
                  className="mt-6 inline-flex h-10 items-center justify-center rounded-[var(--radius-control)] bg-accent px-4 text-sm font-medium text-accent-fg transition-colors hover:bg-accent-hover"
                >
                  {plan.monthly_price_minor === 0 ? "Start free" : `Choose ${plan.name}`}
                </Link>
              </li>
            ))}
          </ul>
        )}

        <p className="mx-auto mt-8 max-w-2xl text-center text-sm text-fg-subtle">
          Need custom limits, an API or a security review? Enterprise plans are arranged
          directly. Use the contact details in the footer of our{" "}
          <Link href="/trust" className="text-accent hover:underline">
            trust centre
          </Link>
          .
        </p>
      </Section>

      <Section tone="subtle">
        <SectionHeading title="Questions about pricing" />
        <dl className="mx-auto mt-10 max-w-2xl space-y-6">
          {FAQ.map((item) => (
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
