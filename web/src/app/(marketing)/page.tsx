import type { Metadata } from "next";

import { SITE_NAME, SITE_URL } from "@/lib/site";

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

export const metadata: Metadata = {
  title: "Turn your website into a customer acquisition engine",
  description:
    "Bridgga finds the companies most likely to need your product, identifies the right decision makers, starts relevant conversations, and connects every conversation to revenue.",
  alternates: { canonical: "/" },
  openGraph: {
    title: "Bridgga — turn your website into a customer acquisition engine",
    description:
      "AI finds the companies most likely to need your product, identifies the right decision makers, and connects every conversation to revenue. Built for African businesses.",
    url: "/",
    type: "website",
  },
};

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
    { "@type": "Organization", name: SITE_NAME, url: SITE_URL },
    { "@type": "WebSite", name: SITE_NAME, url: SITE_URL },
  ],
};

export default function HomePage() {
  return (
    <>
      <script
        type="application/ld+json"
        // Static, built from constants above: nothing user-supplied reaches it.
        dangerouslySetInnerHTML={{ __html: JSON.stringify(STRUCTURED_DATA) }}
      />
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
