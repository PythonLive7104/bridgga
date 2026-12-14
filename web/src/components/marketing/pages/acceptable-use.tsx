import type { Metadata } from "next";
import { useTranslations } from "next-intl";

import { Clause, LegalPage } from "@/components/marketing/legal-page";
import type { Locale } from "@/i18n/config";
import { marketingTranslator, pageAlternates } from "@/i18n/marketing";
import { withSocial } from "@/lib/seo";
import { SITE_NAME } from "@/lib/site";

export function acceptableUseMetadata(locale: Locale): Metadata {
  const t = marketingTranslator(locale);
  return withSocial({
    title: t("acceptable.title"),
    description: t("acceptable.description"),
    alternates: pageAlternates(locale, "/acceptable-use"),
  });
}

export function AcceptableUsePage() {
  const t = useTranslations("acceptable");
  const list = (prefix: string, count: number) => (
    <ul className="list-disc space-y-1 pl-5">
      {Array.from({ length: count }, (_, i) => (
        <li key={i}>{t(`${prefix}${i + 1}`)}</li>
      ))}
    </ul>
  );

  return (
    <LegalPage title={t("title")} updated="2026-12-06" intro={t("intro", { site: SITE_NAME })}>
      <Clause title={t("mustNot")}>{list("m", 7)}</Clause>
      <Clause title={t("enforceTitle")}>{list("e", 4)}</Clause>
      <Clause title={t("brokenTitle")}>
        <p>{t("broken")}</p>
      </Clause>
      <Clause title={t("reportTitle")}>
        <p>{t("report", { site: SITE_NAME })}</p>
      </Clause>
    </LegalPage>
  );
}
