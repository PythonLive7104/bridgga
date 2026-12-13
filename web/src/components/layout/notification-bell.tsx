"use client";

import { Bell } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { useMarkRead, useNotifications } from "@/lib/hooks/use-notifications";

/** The bell. A count when there is something unread, a list when opened. */
export function NotificationBell() {
  const t = useTranslations("bell");
  const locale = useLocale();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const { unread, notifications, isError } = useNotifications();
  const markRead = useMarkRead();

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (!ref.current?.contains(event.target as Node)) setOpen(false);
    };
    const esc = (event: KeyboardEvent) => event.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-label={unread ? t("titleUnread", { count: unread }) : t("title")}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="relative grid size-9 place-items-center rounded-[var(--radius-control)] text-fg-muted transition-colors hover:bg-bg-subtle hover:text-fg"
      >
        <Bell className="size-4" />
        {unread > 0 ? (
          <span className="absolute right-1 top-1 grid min-w-4 place-items-center rounded-full bg-accent px-1 text-[10px] font-semibold leading-4 text-white">
            {unread > 9 ? "9+" : unread}
          </span>
        ) : null}
      </button>

      {open ? (
        <div className="absolute right-0 z-50 mt-2 w-80 rounded-[var(--radius-card)] border border-border bg-bg shadow-lg">
          <div className="flex items-center justify-between border-b border-border px-3 py-2">
            <span className="text-sm font-medium text-fg">{t("title")}</span>
            {unread > 0 ? (
              <button
                type="button"
                onClick={() => markRead.mutate("all")}
                className="text-xs text-accent hover:underline"
              >
                {t("markAll")}
              </button>
            ) : null}
          </div>
          <ul className="max-h-96 overflow-y-auto">
            {isError ? (
              <li className="px-3 py-6 text-center text-sm text-fg-muted">
                {t("loadFailed")}
              </li>
            ) : notifications.length === 0 ? (
              <li className="px-3 py-6 text-center text-sm text-fg-muted">
                {t("empty")}
              </li>
            ) : (
              notifications.map((n) => (
                <li key={n.id} className="border-b border-border last:border-0">
                  <Link
                    href={n.link || "/dashboard"}
                    onClick={() => {
                      if (!n.read) markRead.mutate(n.id);
                      setOpen(false);
                    }}
                    className="block px-3 py-2 hover:bg-bg-subtle"
                  >
                    <span className="flex items-start gap-2">
                      {!n.read ? (
                        <span
                          aria-label={t("unread")}
                          className="mt-1.5 size-2 shrink-0 rounded-full bg-accent"
                        />
                      ) : (
                        <span className="mt-1.5 size-2 shrink-0" />
                      )}
                      <span className="min-w-0">
                        <span className="block truncate text-sm font-medium text-fg">
                          {n.title}
                        </span>
                        {n.body ? (
                          <span className="block truncate text-xs text-fg-muted">
                            {n.body}
                          </span>
                        ) : null}
                        <span className="block text-xs text-fg-muted">
                          {new Date(n.created_at).toLocaleString(locale)}
                        </span>
                      </span>
                    </span>
                  </Link>
                </li>
              ))
            )}
          </ul>
          <div className="border-t border-border px-3 py-2 text-right">
            <Link
              href="/settings/notifications"
              onClick={() => setOpen(false)}
              className="text-xs text-fg-muted hover:text-fg"
            >
              {t("settings")}
            </Link>
          </div>
        </div>
      ) : null}
    </div>
  );
}
