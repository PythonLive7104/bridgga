import type { Metadata } from "next";
import { useTranslations } from "next-intl";

import { Clause, LegalPage } from "@/components/marketing/legal-page";
import { linkTo } from "@/components/marketing/pages/rich";
import type { Locale } from "@/i18n/config";
import { localePath, marketingTranslator, pageAlternates } from "@/i18n/marketing";
import { withSocial } from "@/lib/seo";
import { LEGAL_ENTITY, SITE_NAME } from "@/lib/site";

export function termsMetadata(locale: Locale): Metadata {
  const t = marketingTranslator(locale);
  return withSocial({
    title: t("terms.title"),
    description: t("terms.description"),
    alternates: pageAlternates(locale, "/terms"),
  });
}

export function TermsPage({ locale }: { locale: Locale }) {
  const t = useTranslations("terms");
  const who = LEGAL_ENTITY || SITE_NAME;
  const site = { site: SITE_NAME };
  return (
    <LegalPage
      title={t("title")}
      updated="2026-12-06"
      intro={t("intro", { who, site: SITE_NAME })}
    >
      <Clause title={t("c1")}>
        <p>{t("c1p", site)}</p>
      </Clause>
      <Clause title={t("c2")}>
        <p>{t("c2p")}</p>
      </Clause>
      <Clause title={t("c3")}>
        <p>{t.rich("c3p", { link: linkTo(localePath(locale, "/acceptable-use")) })}</p>
      </Clause>
      <Clause title={t("c4")}>
        <p>{t.rich("c4p", { link: linkTo(localePath(locale, "/privacy")) })}</p>
      </Clause>
      <Clause title={t("c5")}>
        <p>{t("c5p")}</p>
      </Clause>
      <Clause title={t("c6")}>
        <p>{t("c6p")}</p>
      </Clause>
      <Clause title={t("c7")}>
        <p>{t("c7p")}</p>
      </Clause>
      <Clause title={t("c8")}>
        <p>{t("c8p")}</p>
      </Clause>
      <Clause title={t("c9")}>
        <p>{t("c9p")}</p>
      </Clause>
      <Clause title={t("c10")}>
        <p>{t("c10p")}</p>
      </Clause>
    </LegalPage>
  );
}
