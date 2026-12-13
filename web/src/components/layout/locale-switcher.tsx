"use client";

import { useLocale, useTranslations } from "next-intl";
import { useRouter } from "next/navigation";
import * as React from "react";

import { apiFetch } from "@/lib/api/client";
import { LOCALES, LOCALE_COOKIE, LOCALE_NAMES, isLocale } from "@/i18n/config";

/**
 * Switch the app's language.
 *
 * Two writes, for two readers: a cookie, so the server renders the next page
 * in the right language straight away, and the user's saved locale, so the
 * choice follows them to another browser. The second is best effort: losing
 * it only costs a second click on a new device, and it must not block the
 * switch.
 */
export function LocaleSwitcher() {
  const current = useLocale();
  const t = useTranslations("topbar");
  const router = useRouter();
  const [, startTransition] = React.useTransition();

  function choose(next: string) {
    if (!isLocale(next) || next === current) return;
    document.cookie = `${LOCALE_COOKIE}=${next}; path=/; max-age=31536000; samesite=lax`;
    void apiFetch("/api/v1/me", { method: "PATCH", body: { locale: next } }).catch(
      () => {},
    );
    startTransition(() => router.refresh());
  }

  return (
    <select
      aria-label={t("language")}
      value={current}
      onChange={(event) => choose(event.target.value)}
      className="h-9 rounded-[var(--radius-control)] border border-border bg-bg px-2 text-sm text-fg-muted"
    >
      {LOCALES.map((code) => (
        <option key={code} value={code}>
          {LOCALE_NAMES[code]}
        </option>
      ))}
    </select>
  );
}
