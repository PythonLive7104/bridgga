import type { Metadata } from "next";
import { useTranslations } from "next-intl";

import { Clause, LegalPage } from "@/components/marketing/legal-page";
import { linkTo } from "@/components/marketing/pages/rich";
import type { Locale } from "@/i18n/config";
import { localePath, marketingTranslator, pageAlternates } from "@/i18n/marketing";
import { withSocial } from "@/lib/seo";
import { HOSTING_PROVIDER } from "@/lib/site";

export function trustMetadata(locale: Locale): Metadata {
  const t = marketingTranslator(locale);
  return withSocial({
    title: t("trust.title"),
    description: t("trust.description"),
    alternates: pageAlternates(locale, "/trust"),
  });
}

/** Provider names are not translated; the name column falls back to the provider. */
const SUBPROCESSORS = [
  { n: 1, name: "Resend" },
  { n: 2, name: null },
  { n: 3, name: "Bachs" },
  { n: 4, name: "Sentry" },
  { n: 5, name: null },
] as const;

export function TrustPage({ locale }: { locale: Locale }) {
  const t = useTranslations("trust");
  const list = (prefix: string, count: number) => (
    <ul className="list-disc space-y-1 pl-5">
      {Array.from({ length: count }, (_, i) => (
        <li key={i}>{t(`${prefix}${i + 1}`)}</li>
      ))}
    </ul>
  );

  return (
    <LegalPage title={t("title")} updated="2026-12-06" intro={t("intro")}>
      <Clause title={t("securityTitle")}>{list("sec", 6)}</Clause>

      <Clause title={t("certTitle")}>
        <p>{t("cert")}</p>
      </Clause>

      <Clause title={t("privacyTitle")}>
        <ul className="list-disc space-y-1 pl-5">
          <li>{t("priv1")}</li>
          <li>{t("priv2")}</li>
          <li>{t.rich("priv3", { link: linkTo(localePath(locale, "/privacy")) })}</li>
        </ul>
      </Clause>

      <Clause title={t("complianceTitle")}>{list("comp", 3)}</Clause>

      <section id="subprocessors" className="scroll-mt-24">
        <h2 className="mb-3 text-lg font-semibold text-fg">{t("subTitle")}</h2>
        <div className="overflow-x-auto rounded-[var(--radius-card)] border border-border">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">{t("subCaption")}</caption>
            <thead className="bg-bg-subtle text-fg-subtle">
              <tr>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t("colProvider")}
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t("colPurpose")}
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  {t("colWhen")}
                </th>
              </tr>
            </thead>
            <tbody>
              {SUBPROCESSORS.map((row) => (
                <tr key={row.n} className="border-t border-border align-top">
                  <th scope="row" className="px-4 py-3 font-medium text-fg">
                    {row.name ?? t(`sp${row.n}Name`)}
                  </th>
                  <td className="px-4 py-3">{t(`sp${row.n}Purpose`)}</td>
                  <td className="px-4 py-3">{t(`sp${row.n}When`)}</td>
                </tr>
              ))}
              {HOSTING_PROVIDER ? (
                <tr className="border-t border-border align-top">
                  <th scope="row" className="px-4 py-3 font-medium text-fg">
                    {HOSTING_PROVIDER}
                  </th>
                  <td className="px-4 py-3">{t("hostingPurpose")}</td>
                  <td className="px-4 py-3">{t("hostingWhen")}</td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </section>

      <Clause title={t("availTitle")}>
        <p>{t("avail")}</p>
      </Clause>

      <Clause title={t("incidentTitle")}>
        <p>{t("incident")}</p>
      </Clause>

      <Clause title={t("reportTitle")}>
        <p>{t("report")}</p>
      </Clause>
    </LegalPage>
  );
}
