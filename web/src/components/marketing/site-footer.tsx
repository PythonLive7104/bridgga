import Link from "next/link";

import { Wordmark } from "@/components/brand";

/**
 * Multi-column footer.
 *
 * Links only to pages that exist. PRD section 11 lists many more routes, but
 * PRD sections 13 to 15 forbid thin pages made just to fill a route list, so
 * each is added here when it has something real to say, not before.
 */
const COLUMNS: { heading: string; links: { href: string; label: string }[] }[] = [
  {
    heading: "Product",
    links: [
      { href: "/#how-it-works", label: "How it works" },
      { href: "/pricing", label: "Pricing" },
      { href: "/freelancers", label: "For freelancers" },
      { href: "/tools/website-audit", label: "Free website sales audit" },
    ],
  },
  {
    heading: "Trust",
    links: [
      { href: "/trust", label: "Trust centre" },
      { href: "/privacy", label: "Privacy policy" },
      { href: "/terms", label: "Terms of service" },
      { href: "/acceptable-use", label: "Acceptable use" },
    ],
  },
  {
    heading: "Account",
    links: [
      { href: "/auth/login", label: "Sign in" },
      { href: "/auth/signup", label: "Create an account" },
    ],
  },
];

export function SiteFooter() {
  return (
    <footer className="border-t border-border bg-bg-subtle">
      <div className="mx-auto max-w-6xl px-4 py-14">
        <div className="grid grid-cols-2 gap-8 sm:grid-cols-3 lg:grid-cols-3">
          {COLUMNS.map((column) => (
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
              &copy; {new Date().getFullYear()} Bridgga. Built for African businesses.
              Ready for the world.
            </p>
          </div>
          <p className="text-sm text-fg-subtle">
            Compliant outreach only. We do not sell scraped personal data.
          </p>
        </div>
      </div>
    </footer>
  );
}
