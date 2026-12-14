"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import type { Locale } from "@/i18n/config";

/**
 * Links to the same page in the other language.
 *
 * Reads the address rather than being told it, because the header is shared by
 * every public page. English lives at the root and French under `/fr`.
 */
export function LanguageLink({
  locale,
  label,
  ariaLabel,
}: {
  locale: Locale;
  label: string;
  ariaLabel: string;
}) {
  const pathname = usePathname() || "/";
  const onFrench = pathname === "/fr" || pathname.startsWith("/fr/");
  const target = onFrench
    ? pathname.replace(/^\/fr/, "") || "/"
    : pathname === "/"
      ? "/fr"
      : `/fr${pathname}`;

  return (
    <Link
      href={target}
      hrefLang={locale === "en" ? "fr" : "en"}
      lang={locale === "en" ? "fr" : "en"}
      aria-label={ariaLabel}
      className="rounded-md px-2 py-2 text-sm text-fg-muted transition-colors hover:bg-bg-subtle hover:text-fg"
    >
      {label}
    </Link>
  );
}
