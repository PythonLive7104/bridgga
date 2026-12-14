import type { Metadata } from "next";
import { useTranslations } from "next-intl";

import { JsonLd } from "@/components/marketing/json-ld";
import { WebsiteAuditTool } from "@/components/marketing/website-audit-tool";
import type { Locale } from "@/i18n/config";
import { localePath, marketingTranslator, pageAlternates } from "@/i18n/marketing";
import { withSocial } from "@/lib/seo";

/**
 * The website sales audit, as a free tool (PRD sections 17 and 49).
 *
 * Public, in the marketing route group, and it asks for nothing. Section 17
 * says "useful free result, optional signup" in that order: the result is
 * shown in full before anything is requested, because a tool that holds the
 * answer hostage is an ad with a text field.
 *
 * The structured data is the point as much as the copy. This page is meant to
 * be found by somebody searching "is my website converting", and an answer
 * engine can only quote what it can parse (section 20).
 */
export function websiteAuditMetadata(locale: Locale): Metadata {
  const t = marketingTranslator(locale);
  return withSocial({
    title: t("audit.title"),
    description: t("audit.description"),
    alternates: pageAlternates(locale, "/tools/website-audit"),
    openGraph: {
      title: t("audit.ogTitle"),
      description: t("audit.description"),
      url: localePath(locale, "/tools/website-audit"),
      type: "website",
      locale,
    },
  });
}

export function WebsiteAuditPage({ locale }: { locale: Locale }) {
  const t = useTranslations("audit");
  const data = {
    "@context": "https://schema.org",
    "@graph": [
      {
        "@type": "WebApplication",
        name: t("title"),
        description: t("description"),
        applicationCategory: "BusinessApplication",
        operatingSystem: "Any",
        inLanguage: locale,
        offers: { "@type": "Offer", price: "0", priceCurrency: "USD" },
      },
      {
        "@type": "FAQPage",
        mainEntity: [1, 2, 3].map((n) => ({
          "@type": "Question",
          name: t(`faq${n}q`),
          acceptedAnswer: { "@type": "Answer", text: t(`faq${n}a`) },
        })),
      },
    ],
  };

  return (
    <>
      <JsonLd data={data} />
      <WebsiteAuditTool />
    </>
  );
}
