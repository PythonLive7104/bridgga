import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";

import {
  AgentModesPanel,
  OutreachComparePanel,
  PipelineBoardPanel,
  RevenuePanel,
  SignalEvidencePanel,
  WhyContactPanel,
} from "@/components/marketing/panels";
import { Reveal } from "@/components/marketing/reveal";
import { Section, SectionHeading, StatBand } from "@/components/marketing/section";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import type { Locale } from "@/i18n/config";
import { localePath } from "@/i18n/marketing";
import { countryName } from "@/lib/country";
import { CONTACT_EMAIL } from "@/lib/site";

/* -------------------------------------------------------------------------- */
/* Problem                                                                     */
/* -------------------------------------------------------------------------- */

const SCORECARD = [
  { metric: "emailsSent", verdict: "notAGoal", tone: "negative" as const },
  { metric: "databaseSize", verdict: "notAMoat", tone: "negative" as const },
  { metric: "openRate", verdict: "weakProxy", tone: "warm" as const },
  { metric: "qualified", verdict: "counts", tone: "positive" as const },
  { metric: "meetings", verdict: "counts", tone: "positive" as const },
  { metric: "revenue", verdict: "thePoint", tone: "positive" as const },
];

export function ProblemSection() {
  const t = useTranslations("problem");
  return (
    <Section tone="subtle">
      <div className="grid items-center gap-12 lg:grid-cols-2">
        <Reveal>
          <SectionHeading
            align="left"
            eyebrow={t("eyebrow")}
            title={t("title")}
            description={t("description")}
          />
          <p className="mt-4 max-w-xl text-fg-muted">{t("body")}</p>
        </Reveal>

        <Reveal delay={100}>
          <Card>
            <CardContent className="divide-y divide-border p-0">
              {SCORECARD.map((row) => (
                <div
                  key={row.metric}
                  className="flex items-center justify-between gap-4 px-5 py-3.5"
                >
                  <span className="text-sm text-fg">{t(row.metric)}</span>
                  <Badge tone={row.tone}>{t(row.verdict)}</Badge>
                </div>
              ))}
            </CardContent>
          </Card>
        </Reveal>
      </div>
    </Section>
  );
}

/* -------------------------------------------------------------------------- */
/* The three questions (PRD section 136)                                       */
/* -------------------------------------------------------------------------- */

export function ThreeQuestionsSection() {
  const t = useTranslations("three");
  return (
    <Section>
      <Reveal>
        <SectionHeading eyebrow={t("eyebrow")} title={t("title")} />
      </Reveal>

      <div className="mt-14 grid gap-5 lg:grid-cols-3">
        {[1, 2, 3].map((n, index) => (
          <Reveal key={n} delay={index * 90}>
            <Card className="h-full">
              <CardContent className="flex h-full flex-col gap-3 p-6">
                <div className="flex items-center gap-2">
                  <span
                    aria-hidden
                    className="tabular grid size-6 place-items-center rounded-full bg-accent-subtle text-xs font-semibold text-accent"
                  >
                    {n}
                  </span>
                  <Badge>{t(`p${n}Label`)}</Badge>
                </div>
                <h3 className="text-lg font-semibold tracking-tight text-fg">
                  {t(`p${n}Question`)}
                </h3>
                <p className="text-sm text-fg-muted">{t(`p${n}Answer`)}</p>
              </CardContent>
            </Card>
          </Reveal>
        ))}
      </div>
    </Section>
  );
}

/* -------------------------------------------------------------------------- */
/* Signals and evidence                                                        */
/* -------------------------------------------------------------------------- */

export function EvidenceSection() {
  const t = useTranslations("evidence");
  return (
    <Section>
      <Reveal>
        <SectionHeading
          eyebrow={t("eyebrow")}
          title={t("title")}
          description={t("description")}
        />
      </Reveal>

      <div className="mt-14 grid gap-6 lg:grid-cols-2">
        <Reveal>
          <SignalEvidencePanel />
        </Reveal>
        <Reveal delay={100}>
          <WhyContactPanel />
        </Reveal>
      </div>
    </Section>
  );
}

/* -------------------------------------------------------------------------- */
/* Outreach                                                                    */
/* -------------------------------------------------------------------------- */

export function OutreachSection() {
  const t = useTranslations("outreach");
  return (
    <Section tone="subtle">
      <Reveal>
        <SectionHeading
          eyebrow={t("eyebrow")}
          title={t("title")}
          description={t("description")}
        />
      </Reveal>

      <Reveal className="mt-14" delay={80}>
        <OutreachComparePanel />
      </Reveal>

      <Reveal className="mt-8" delay={140}>
        <div className="rounded-[var(--radius-card)] border border-border bg-surface p-5">
          <h3 className="text-sm font-semibold text-fg">{t("beforeTitle")}</h3>
          <p className="mt-1 text-sm text-fg-muted">{t("beforeBody")}</p>
          <div className="mt-4 flex flex-wrap gap-2">
            {["b1", "b2", "b3", "b4", "b5", "b6"].map((key) => (
              <Badge key={key}>{t(key)}</Badge>
            ))}
          </div>
        </div>
      </Reveal>
    </Section>
  );
}

/* -------------------------------------------------------------------------- */
/* AI sales agent                                                              */
/* -------------------------------------------------------------------------- */

export function AgentSection() {
  const t = useTranslations("agent");
  return (
    <Section>
      <Reveal>
        <SectionHeading
          eyebrow={t("eyebrow")}
          title={t("title")}
          description={t("description")}
        />
      </Reveal>

      <Reveal className="mt-14" delay={80}>
        <AgentModesPanel />
      </Reveal>

      <Reveal className="mt-6" delay={120}>
        <p className="mx-auto max-w-2xl text-center text-sm text-fg-subtle">
          {t("footnote")}
        </p>
      </Reveal>
    </Section>
  );
}

/* -------------------------------------------------------------------------- */
/* Pipeline and revenue -- the differentiator, so it gets the most weight       */
/* -------------------------------------------------------------------------- */

export function RevenueSection() {
  const t = useTranslations("revenue");
  return (
    <Section tone="wash">
      <Reveal>
        <SectionHeading
          eyebrow={t("eyebrow")}
          title={t("title")}
          description={t("description")}
        />
      </Reveal>

      <div className="mt-14 grid gap-6 lg:grid-cols-[1fr_1.15fr]">
        <Reveal>
          <PipelineBoardPanel />
        </Reveal>
        <Reveal delay={100}>
          <RevenuePanel />
        </Reveal>
      </div>

      <Reveal className="mt-10" delay={160}>
        <StatBand
          items={[1, 2, 3, 4].map((n) => ({
            value: t(`s${n}Value`),
            label: t(`s${n}Label`),
          }))}
        />
        <p className="mt-3 text-center text-xs text-fg-subtle">{t("note")}</p>
      </Reveal>
    </Section>
  );
}

/* -------------------------------------------------------------------------- */
/* Africa-first                                                                */
/* -------------------------------------------------------------------------- */

const MARKETS: [string, string][] = [
  ["NG", "Nigeria"],
  ["KE", "Kenya"],
  ["GH", "Ghana"],
  ["ZA", "South Africa"],
  ["EG", "Egypt"],
  ["RW", "Rwanda"],
  ["UG", "Uganda"],
  ["TZ", "Tanzania"],
  ["SN", "Senegal"],
  ["CI", "Côte d'Ivoire"],
];

const CHANNEL_MIX: { code: string; name: string; channels: string; currency: string }[] = [
  { code: "NG", name: "Nigeria", channels: "emailWhatsapp", currency: "NGN" },
  { code: "KE", name: "Kenya", channels: "emailWhatsapp", currency: "KES" },
  { code: "ZA", name: "South Africa", channels: "emailLinkedin", currency: "ZAR" },
  { code: "GH", name: "Ghana", channels: "emailWhatsapp", currency: "GHS" },
  { code: "FR", name: "France", channels: "emailOnly", currency: "EUR" },
];

export function AfricaSection() {
  const t = useTranslations("africa");
  const locale = useLocale();
  return (
    <Section>
      <div className="grid items-start gap-12 lg:grid-cols-2">
        <Reveal>
          <SectionHeading
            align="left"
            eyebrow={t("eyebrow")}
            title={t("title")}
            description={t("description")}
          />
          <p className="mt-4 max-w-xl text-fg-muted">{t("body")}</p>

          <div className="mt-7 flex flex-wrap gap-2">
            {MARKETS.map(([code, name]) => (
              <Badge key={code}>{countryName(code, locale, name)}</Badge>
            ))}
          </div>
        </Reveal>

        <Reveal delay={100}>
          <Card>
            <CardContent className="p-0">
              <div className="border-b border-border px-5 py-3">
                <h3 className="text-sm font-semibold text-fg">{t("channelMix")}</h3>
                <p className="mt-0.5 text-xs text-fg-muted">{t("channelNote")}</p>
              </div>
              <dl className="divide-y divide-border">
                {CHANNEL_MIX.map((row) => (
                  <div
                    key={row.code}
                    className="flex items-center justify-between gap-4 px-5 py-3"
                  >
                    <dt className="text-sm text-fg">
                      {countryName(row.code, locale, row.name)}
                    </dt>
                    <dd className="flex items-center gap-2">
                      <span className="text-sm text-fg-muted">{t(row.channels)}</span>
                      <Badge>{row.currency}</Badge>
                    </dd>
                  </div>
                ))}
              </dl>
            </CardContent>
          </Card>
        </Reveal>
      </div>
    </Section>
  );
}

/* -------------------------------------------------------------------------- */
/* Integrations -- named in text, not as borrowed logos                        */
/* -------------------------------------------------------------------------- */

/** Product names are not translated; only the group headings are. */
const INTEGRATION_GROUPS = [
  { group: "email", items: ["Gmail", "Outlook", "SMTP", "Amazon SES", "SendGrid", "Postmark"] },
  { group: "calendar", items: ["Google Calendar", "Microsoft Calendar", "Calendly", "Cal.com"] },
  { group: "crm", items: ["HubSpot", "Salesforce", "Pipedrive", "Zoho", "Close"] },
  { group: "messaging", items: ["WhatsApp Business Platform", "SMS"] },
  { group: "payments", items: ["Paystack", "Flutterwave", "Stripe"] },
];

export function IntegrationsSection() {
  const t = useTranslations("integrations");
  return (
    <Section tone="subtle">
      <Reveal>
        <SectionHeading
          eyebrow={t("eyebrow")}
          title={t("title")}
          description={t("description")}
        />
      </Reveal>

      <div className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {INTEGRATION_GROUPS.map((group, index) => (
          <Reveal key={group.group} delay={index * 60}>
            <Card className="h-full">
              <CardContent className="p-5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-fg-subtle">
                  {t(group.group)}
                </h3>
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {group.items.map((item) => (
                    <Badge key={item}>{item}</Badge>
                  ))}
                </div>
              </CardContent>
            </Card>
          </Reveal>
        ))}
      </div>

      <Reveal className="mt-6" delay={200}>
        <p className="text-center text-xs text-fg-subtle">{t("note")}</p>
      </Reveal>
    </Section>
  );
}

/* -------------------------------------------------------------------------- */
/* FAQ -- question headings with direct answers (PRD section 20)               */
/* -------------------------------------------------------------------------- */

export const HOME_FAQ_KEYS = [1, 2, 3, 4, 5, 6] as const;

export function FaqSection() {
  const t = useTranslations("faq");
  return (
    <Section tone="subtle" aria-labelledby="faq-heading">
      <div className="mx-auto max-w-3xl">
        <Reveal>
          <h2 id="faq-heading" className="text-headline text-center text-fg">
            {t("heading")}
          </h2>
        </Reveal>

        <div className="mt-12 space-y-3">
          {HOME_FAQ_KEYS.map((n, index) => (
            <Reveal key={n} delay={index * 50}>
              <details className="group rounded-[var(--radius-card)] border border-border bg-surface px-5 py-4 transition-colors hover:border-border-strong">
                <summary className="flex cursor-pointer list-none items-center justify-between gap-4 text-sm font-medium text-fg">
                  {t(`q${n}`)}
                  <span
                    aria-hidden
                    className="shrink-0 text-lg leading-none text-fg-subtle transition-transform group-open:rotate-45"
                  >
                    +
                  </span>
                </summary>
                <p className="mt-3 text-sm text-fg-muted">{t(`a${n}`)}</p>
              </details>
            </Reveal>
          ))}
        </div>
      </div>
    </Section>
  );
}

/* -------------------------------------------------------------------------- */
/* Final CTA                                                                   */
/* -------------------------------------------------------------------------- */

export function FinalCtaSection() {
  const t = useTranslations("finalCta");
  const locale = useLocale() as Locale;
  return (
    <Section tone="wash">
      <div className="mx-auto max-w-2xl text-center">
        <Reveal>
          <h2 className="text-headline text-fg">{t("title")}</h2>
          <p className="mx-auto mt-5 max-w-xl text-fg-muted">{t("body")}</p>
          <div className="mt-8 flex flex-col items-center justify-center gap-3 sm:flex-row">
            <Link
              href="/auth/signup"
              className="inline-flex h-12 w-full items-center justify-center rounded-[var(--radius-control)] bg-accent px-7 text-base font-medium text-accent-fg transition-colors hover:bg-accent-hover sm:w-auto"
            >
              {t("primary")}
            </Link>
            {/* There is no contact page. A button to one was a 404 in every
                crawl, so this is a mailto when an address is configured and
                absent otherwise. */}
            {CONTACT_EMAIL ? (
              <a
                href={`mailto:${CONTACT_EMAIL}`}
                className="inline-flex h-12 w-full items-center justify-center rounded-[var(--radius-control)] border border-border bg-surface px-7 text-base font-medium text-fg transition-colors hover:border-border-strong sm:w-auto"
              >
                {t("talk")}
              </a>
            ) : (
              <Link
                href={localePath(locale, "/pricing")}
                className="inline-flex h-12 w-full items-center justify-center rounded-[var(--radius-control)] border border-border bg-surface px-7 text-base font-medium text-fg transition-colors hover:border-border-strong sm:w-auto"
              >
                {t("pricing")}
              </Link>
            )}
          </div>
        </Reveal>
      </div>
    </Section>
  );
}
