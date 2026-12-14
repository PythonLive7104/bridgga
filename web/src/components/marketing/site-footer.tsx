import Link from "next/link";

import { Wordmark } from "@/components/brand";
import type { Locale } from "@/i18n/config";
import { localePath, marketingTranslator } from "@/i18n/marketing";

/**
 * Multi-column footer.
 *
 * Links only to pages that exist. PRD section 11 lists many more routes, but
 * PRD sections 13 to 15 forbid thin pages made just to fill a route list, so
 * each is added here when it has something real to say, not before.
 */
export function SiteFooter({ locale }: { locale: Locale }) {
  const t = marketingTranslator(locale);
  const to = (path: string) => localePath(locale, path);

  const columns: { heading: string; links: { href: string; label: string }[] }[] = [
    {
      heading: t("footer.product"),
      links: [
        { href: `${to("/")}#how-it-works`, label: t("footer.howItWorks") },
        { href: to("/pricing"), label: t("footer.pricing") },
        { href: to("/freelancers"), label: t("footer.freelancers") },
        { href: to("/tools/website-audit"), label: t("footer.audit") },
      ],
    },
    {
      heading: t("footer.trustHeading"),
      links: [
        { href: to("/trust"), label: t("footer.trustCentre") },
        { href: to("/privacy"), label: t("footer.privacy") },
        { href: to("/terms"), label: t("footer.terms") },
        { href: to("/acceptable-use"), label: t("footer.acceptableUse") },
      ],
    },
    {
      heading: t("footer.account"),
      links: [
        { href: "/auth/login", label: t("footer.signIn") },
        { href: "/auth/signup", label: t("footer.signUp") },
      ],
    },
  ];

  return (
    <footer className="border-t border-border bg-bg-subtle">
      <div className="mx-auto max-w-6xl px-4 py-14">
        <div className="grid grid-cols-2 gap-8 sm:grid-cols-3 lg:grid-cols-3">
          {columns.map((column) => (
            <nav key={column.heading} aria-label={column.heading}>
              <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-fg-subtle">
                {column.heading}
              </h2>
              <ul className="space-y-2">
                {column.links.map((link) => (
                  <li key={link.href}>
                    <Link
                      href={link.href}
                      className="text-sm text-fg-muted transition-colors hover:text-fg"
                    >
                      {link.label}
                    </Link>
                  </li>
                ))}
              </ul>
            </nav>
          ))}
        </div>

        <div className="mt-12 flex flex-col gap-4 border-t border-border pt-6 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-col gap-3">
            {/* Not a link: the footer already carries one home, and a second
                identical destination is an extra stop for keyboard and screen
                reader users without adding a way to get anywhere new. */}
            <Wordmark height={22} className="opacity-80" />
            <p className="text-sm text-fg-subtle">
              {t("footer.copyright", { year: new Date().getFullYear() })}
            </p>
          </div>
          <p className="text-sm text-fg-subtle">{t("footer.compliance")}</p>
        </div>
      </div>
    </footer>
  );
}
