"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import * as React from "react";

import {
  DEFAULT_LOCALE,
  LOCALE_COOKIE,
  isLocale,
  negotiateLocale,
  type Locale,
} from "@/i18n/config";

/**
 * The words live here, not in `messages/`: this component ships with every page,
 * and importing a message file would ship the whole file with it.
 */
const COPY = {
  en: {
    metaTitle: "Page not found",
    title: "That page does not exist",
    body: "The link may be old, or the page may not have been written yet. These do exist:",
    home: "Home",
    pricing: "Pricing",
    audit: "Free website sales audit",
    signIn: "Sign in",
  },
  fr: {
    metaTitle: "Page introuvable",
    title: "Cette page n'existe pas",
    body: "Le lien est peut-être ancien, ou la page n'a pas encore été écrite. Celles-ci existent :",
    home: "Accueil",
    pricing: "Tarifs",
    audit: "Audit commercial gratuit de votre site",
    signIn: "Se connecter",
  },
} satisfies Record<Locale, Record<string, string>>;

/** A `/fr` address wins, then the chosen language, then the browser's. */
function readerLocale(pathname: string): Locale {
  if (pathname === "/fr" || pathname.startsWith("/fr/")) return "fr";
  const stored = document.cookie
    .split("; ")
    .find((part) => part.startsWith(`${LOCALE_COOKIE}=`))
    ?.split("=")[1];
  if (isLocale(stored)) return stored;
  return negotiateLocale(navigator.languages.join(",")) ?? DEFAULT_LOCALE;
}

/**
 * The 404 page is prerendered once for every address, so it cannot know the
 * language on the server. It starts in English and switches in the browser.
 */
export function NotFoundContent() {
  const pathname = usePathname();
  const [locale, setLocale] = React.useState<Locale>(DEFAULT_LOCALE);

  React.useEffect(() => {
    const next = readerLocale(pathname);
    const previous = document.documentElement.lang;
    setLocale(next);
    document.documentElement.lang = next;

    // Next writes the page's metadata title after this runs, so keep ours in place.
    const title = `${COPY[next].metaTitle} | Bridgga`;
    const keepTitle = () => {
      if (document.title !== title) document.title = title;
    };
    keepTitle();
    const observer = new MutationObserver(keepTitle);
    observer.observe(document.head, {
      childList: true,
      subtree: true,
      characterData: true,
    });

    return () => {
      observer.disconnect();
      document.documentElement.lang = previous;
    };
  }, [pathname]);

  const t = COPY[locale];
  const prefix = locale === "fr" ? "/fr" : "";
  const links = [
    { href: prefix || "/", label: t.home },
    { href: `${prefix}/pricing`, label: t.pricing },
    { href: `${prefix}/tools/website-audit`, label: t.audit },
    { href: "/auth/login", label: t.signIn },
  ];

  return (
    <main
      id="main"
      className="mx-auto flex min-h-dvh max-w-xl flex-col justify-center px-4 py-20"
    >
      <p className="text-sm font-medium text-accent">404</p>
      <h1 className="mt-2 text-3xl font-semibold tracking-tight text-fg">{t.title}</h1>
      <p className="mt-3 text-fg-muted">{t.body}</p>
      <ul className="mt-5 space-y-2 text-sm">
        {links.map((link) => (
          <li key={link.href}>
            <Link className="text-accent hover:underline" href={link.href}>
              {link.label}
            </Link>
          </li>
        ))}
      </ul>
    </main>
  );
}
