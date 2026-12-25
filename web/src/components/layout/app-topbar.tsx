"use client";

import { LogOut, Search } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";

import { LocaleSwitcher } from "@/components/layout/locale-switcher";
import { MobileNav } from "@/components/layout/mobile-nav";
import { WebsiteSwitcher } from "@/components/layout/website-switcher";
import { NotificationBell } from "@/components/layout/notification-bell";
import { ThemeToggle } from "@/components/theme-toggle";
import { Badge } from "@/components/ui/badge";
import { logout } from "@/lib/api/auth";
import { ApiError } from "@/lib/api/client";
import { useSession } from "@/lib/hooks/use-session";

/**
 * Top bar: organization switcher, global search, notifications, identity.
 *
 * The switcher writes the chosen organization's public id into the
 * X-Organization header on subsequent requests; it never grants access on its
 * own, since the server re-verifies membership every time.
 */
export function AppTopbar() {
  const t = useTranslations("topbar");
  const { me, organization, role, isLoading, error } = useSession();

  // Signed out, or the session ran out: the API answers 401 or 403, and without
  // this the screen stayed up, empty, saying there was no organization.
  const signedOut =
    error instanceof ApiError && (error.status === 401 || error.status === 403);
  React.useEffect(() => {
    if (signedOut) window.location.assign("/auth/login");
  }, [signedOut]);

  // A full page load afterwards, so nothing of this account stays in memory.
  // The endpoint answers 401 once the session is gone, which reads as an error.
  const signOut = () =>
    void logout()
      .catch(() => undefined)
      .finally(() => window.location.assign("/auth/login"));

  return (
    <header className="flex h-14 shrink-0 items-center gap-2 border-b border-border bg-bg px-3 sm:gap-3 sm:px-4">
      <MobileNav />
      <div className="hidden min-w-0 items-center gap-2 sm:flex">
        {isLoading ? (
          <span className="h-5 w-32 animate-pulse rounded bg-bg-subtle" />
        ) : organization ? (
          <>
            <span className="truncate text-sm font-medium text-fg">
              {organization.name}
            </span>
            {role ? <Badge>{role.replace("_", " ")}</Badge> : null}
          </>
        ) : (
          <span className="text-sm text-fg-muted">{t("noOrganization")}</span>
        )}
      </div>

      <WebsiteSwitcher />

      <div className="ml-auto flex items-center gap-1">
        <button
          type="button"
          aria-label={t("search")}
          className="hidden size-9 place-items-center rounded-[var(--radius-control)] text-fg-muted transition-colors hover:bg-bg-subtle hover:text-fg sm:grid"
        >
          <Search className="size-4" />
        </button>
        <div className="hidden lg:block">
          <LocaleSwitcher />
        </div>
        <NotificationBell />
        <div className="hidden lg:block">
          <ThemeToggle />
        </div>
        <button
          type="button"
          onClick={signOut}
          aria-label={t("signOut")}
          title={t("signOut")}
          className="grid size-9 place-items-center rounded-[var(--radius-control)] text-fg-muted transition-colors hover:bg-bg-subtle hover:text-fg"
        >
          <LogOut aria-hidden className="size-4" />
        </button>
        <div
          aria-hidden
          className="ml-1 hidden size-8 place-items-center rounded-full bg-accent-subtle text-xs font-semibold text-accent sm:grid"
        >
          {me?.user.email.slice(0, 1).toUpperCase() ?? "?"}
        </div>
      </div>
    </header>
  );
}
