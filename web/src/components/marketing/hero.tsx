import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";

import { ProspectTablePanel } from "@/components/marketing/panels";
import { Reveal } from "@/components/marketing/reveal";
import { Badge } from "@/components/ui/badge";
import type { Locale } from "@/i18n/config";
import { localePath } from "@/i18n/marketing";
import { countryName } from "@/lib/country";

const MARKET_CODES: [string, string][] = [
  ["NG", "Nigeria"],
  ["KE", "Kenya"],
  ["GH", "Ghana"],
  ["ZA", "South Africa"],
  ["EG", "Egypt"],
];

export function Hero() {
  const t = useTranslations("hero");
  const locale = useLocale() as Locale;

  return (
    <section className="relative overflow-hidden">
      {/* Decorative layers sit behind content and are hidden from assistive
          tech; the grid is masked so it fades out rather than ending abruptly. */}
      <div aria-hidden className="pointer-events-none absolute inset-0 gradient-wash" />
      <div aria-hidden className="pointer-events-none absolute inset-0 grid-texture" />

      <div className="relative mx-auto max-w-6xl px-4 pb-20 pt-20 sm:pt-28">
        <div className="mx-auto max-w-3xl text-center">
          <Badge tone="accent">{t("badge")}</Badge>

          <h1 className="text-display mt-6 text-fg">
            {/* The accent lands on the promise, not the whole headline. */}
            {t.rich("title", {
              accent: (chunks) => <span className="text-accent">{chunks}</span>,
            })}
          </h1>

          <p className="mx-auto mt-6 max-w-2xl text-lg text-fg-muted">{t("sub")}</p>

          <div className="mt-9 flex flex-col items-center justify-center gap-3 sm:flex-row">
            <Link
              href="/auth/signup"
              className="inline-flex h-12 w-full items-center justify-center rounded-[var(--radius-control)] bg-accent px-7 text-base font-medium text-accent-fg shadow-sm transition-colors hover:bg-accent-hover sm:w-auto"
            >
              {t("primary")}
            </Link>
            <Link
              href={`${localePath(locale, "/")}#how-it-works`}
              className="inline-flex h-12 w-full items-center justify-center rounded-[var(--radius-control)] border border-border bg-surface px-7 text-base font-medium text-fg transition-colors hover:border-border-strong sm:w-auto"
            >
              {t("secondary")}
            </Link>
          </div>

          <p className="mt-5 text-sm text-fg-subtle">{t("note")}</p>

          <div className="mt-8 flex flex-wrap items-center justify-center gap-1.5">
            <span className="text-xs text-fg-subtle">{t("launchMarkets")}</span>
            {MARKET_CODES.map(([code, name]) => (
              <Badge key={code}>{countryName(code, locale, name)}</Badge>
            ))}
            <Badge>{t("more")}</Badge>
          </div>
        </div>

        {/* Showing the actual ranked-prospect table this high up is the point:
            the product's claim is about deciding who deserves attention. */}
        <Reveal className="mt-16" delay={120}>
          <ProspectTablePanel />
        </Reveal>
      </div>
    </section>
  );
}
