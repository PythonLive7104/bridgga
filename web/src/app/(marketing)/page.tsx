import { withSocial } from "@/lib/seo";
import type { Metadata } from "next";

import { JsonLd, faqSchema } from "@/components/marketing/json-ld";
import { FAQ } from "@/lib/faq";
import { SITE_DESCRIPTION, SITE_NAME, SITE_URL } from "@/lib/site";

import { Hero } from "@/components/marketing/hero";
import { PipelineWalkthrough } from "@/components/marketing/pipeline-walkthrough";
import {
  AfricaSection,
  AgentSection,
  EvidenceSection,
  FaqSection,
  FinalCtaSection,
  IntegrationsSection,
  OutreachSection,
  ProblemSection,
  RevenueSection,
  ThreeQuestionsSection,
} from "@/components/marketing/sections";

export const metadata: Metadata = withSocial({
  title: "Turn your website into a customer acquisition engine",
  description:
    "Give Bridgga your website. It finds the companies most likely to need what you sell, drafts the outreach for you to approve, and tracks replies through to revenue.",
  alternates: { canonical: "/" },
  openGraph: {
    title: "Bridgga — turn your website into a customer acquisition engine",
    description:
      "AI finds the companies most likely to need your product, identifies the right decision makers, and connects every conversation to revenue. Built for African businesses.",
    url: "/",
    type: "website",
  },
});

/**
 * Homepage.
 *
 * Section order follows PRD section 12. This file is composition only -- each
 * section owns its own content and layout, so reordering the page is a matter
 * of moving one line rather than untangling markup.
 */
const STRUCTURED_DATA = {
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "Organization",
      "@id": `${SITE_URL}/#organization`,
      name: SITE_NAME,
      url: SITE_URL,
      logo: `${SITE_URL}/bridgga-logo-horizontal.png`,
      description: SITE_DESCRIPTION,
    },
    {
      "@type": "WebSite",
      "@id": `${SITE_URL}/#website`,
      name: SITE_NAME,
      url: SITE_URL,
      publisher: { "@id": `${SITE_URL}/#organization` },
    },
    {
      "@type": "SoftwareApplication",
      name: SITE_NAME,
      applicationCategory: "BusinessApplication",
      operatingSystem: "Web",
      description: SITE_DESCRIPTION,
      url: SITE_URL,
      // The free plan is real; paid prices live on /pricing and are not
      // repeated here, so there is one place to keep them true.
      offers: { "@type": "Offer", price: "0", priceCurrency: "USD", name: "Free plan" },
    },
    faqSchema(FAQ),
  ],
};

export default function HomePage() {
  return (
    <>
      <JsonLd data={STRUCTURED_DATA} />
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
