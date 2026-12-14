import type { Metadata } from "next";
import { useTranslations } from "next-intl";

import { Clause, LegalPage } from "@/components/marketing/legal-page";
import { linkTo } from "@/components/marketing/pages/rich";
import type { Locale } from "@/i18n/config";
import { localePath, marketingTranslator, pageAlternates } from "@/i18n/marketing";
import { withSocial } from "@/lib/seo";
import { CONTACT_EMAIL, LEGAL_ENTITY, SITE_NAME } from "@/lib/site";

export function privacyMetadata(locale: Locale): Metadata {
  const t = marketingTranslator(locale);
  return withSocial({
    title: t("privacy.title"),
    description: t("privacy.description"),
    alternates: pageAlternates(locale, "/privacy"),
  });
}

export function PrivacyPage({ locale }: { locale: Locale }) {
  const t = useTranslations("privacy");
  const who = LEGAL_ENTITY || SITE_NAME;
  const trust = localePath(locale, "/trust");
  const list = (prefix: string, count: number) => (
    <ul className="list-disc space-y-1 pl-5">
      {Array.from({ length: count }, (_, i) => (
        <li key={i}>{t(`${prefix}${i + 1}`)}</li>
      ))}
    </ul>
  );

  return (
    <LegalPage
      title={t("title")}
      updated="2026-12-06"
      intro={t("intro", { who, site: SITE_NAME })}
    >
      <Clause title={t("c1")}>
        <p>{t("c1p1")}</p>
        <p>{t("c1p2")}</p>
      </Clause>
      <Clause title={t("c2")}>{list("c2l", 5)}</Clause>
      <Clause title={t("c3")}>
        <p>{t("c3p")}</p>
      </Clause>
      <Clause title={t("c4")}>
        {list("c4l", 4)}
        <p>{t("c4p")}</p>
      </Clause>
      <Clause title={t("c5")}>
        <p>{t("c5p1")}</p>
        <p>{t("c5p2")}</p>
      </Clause>
      <Clause title={t("c6")}>
        <p>{t.rich("c6p", { link: linkTo(`${trust}#subprocessors`, false) })}</p>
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
      <Clause title={t("c11")}>
        <p>{t.rich("c11p", { link: linkTo(trust) })}</p>
      </Clause>
      <Clause title={t("c12")}>
        <p>
          {t("c12p")}
          {CONTACT_EMAIL ? t("c12Questions") : t("c12NoEmail")}
          {CONTACT_EMAIL ? (
            <a className="text-accent hover:underline" href={`mailto:${CONTACT_EMAIL}`}>
              {CONTACT_EMAIL}
            </a>
          ) : null}
        </p>
      </Clause>
    </LegalPage>
  );
}
