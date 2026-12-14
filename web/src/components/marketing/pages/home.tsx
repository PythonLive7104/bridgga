import type { Metadata } from "next";
import { useTranslations } from "next-intl";

import { Hero } from "@/components/marketing/hero";
import { JsonLd, faqSchema } from "@/components/marketing/json-ld";
import { PipelineWalkthrough } from "@/components/marketing/pipeline-walkthrough";
import {
  AfricaSection,
  AgentSection,
  EvidenceSection,
  FaqSection,
  FinalCtaSection,
  HOME_FAQ_KEYS,
  IntegrationsSection,
  OutreachSection,
  ProblemSection,
  RevenueSection,
  ThreeQuestionsSection,
} from "@/components/marketing/sections";
import type { Locale } from "@/i18n/config";
import { localePath, marketingTranslator, pageAlternates } from "@/i18n/marketing";
import { withSocial } from "@/lib/seo";
import { SITE_NAME, SITE_URL } from "@/lib/site";

export function homeMetadata(locale: Locale): Metadata {
  const t = marketingTranslator(locale);
  return withSocial({
    title: t("home.title"),
    description: t("home.description"),
    alternates: pageAlternates(locale, "/"),
    openGraph: {
      title: t("home.ogTitle"),
      description: t("home.ogDescription"),
      url: localePath(locale, "/"),
      type: "website",
      locale,
    },
  });
}

/**
 * Homepage.
 *
 * Section order follows PRD section 12. This file is composition only -- each
 * section owns its own content and layout, so reordering the page is a matter
 * of moving one line rather than untangling markup.
 */
export function HomePage({ locale }: { locale: Locale }) {
  const t = useTranslations("site");
  const tf = useTranslations("faq");
  const url = locale === "en" ? SITE_URL : `${SITE_URL}/fr`;

  const data = {
    "@context": "https://schema.org",
    "@graph": [
      {
        "@type": "Organization",
        "@id": `${SITE_URL}/#organization`,
        name: SITE_NAME,
        url: SITE_URL,
        logo: `${SITE_URL}/bridgga-logo-horizontal.png`,
        description: t("description"),
      },
      {
        "@type": "WebSite",
        "@id": `${SITE_URL}/#website`,
        name: SITE_NAME,
        url: SITE_URL,
        inLanguage: locale,
        publisher: { "@id": `${SITE_URL}/#organization` },
      },
      {
        "@type": "SoftwareApplication",
        name: SITE_NAME,
        applicationCategory: "BusinessApplication",
        operatingSystem: "Web",
        description: t("description"),
        url,
        inLanguage: locale,
        // The free plan is real; paid prices live on /pricing and are not
        // repeated here, so there is one place to keep them true.
        offers: { "@type": "Offer", price: "0", priceCurrency: "USD", name: t("freePlan") },
      },
      faqSchema(
        HOME_FAQ_KEYS.map((n) => ({ question: tf(`q${n}`), answer: tf(`a${n}`) })),
      ),
    ],
  };

  return (
    <>
      <JsonLd data={data} />
      <Hero />
      <ProblemSection />
      <ThreeQuestionsSection />
      <PipelineWalkthrough />
      <EvidenceSection />
      <OutreachSection />
      <AgentSection />
      <RevenueSection />
      <AfricaSection />
      <IntegrationsSection />
      <FaqSection />
      <FinalCtaSection />
    </>
  );
}
