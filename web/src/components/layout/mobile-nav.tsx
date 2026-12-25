"use client";

import { Menu, X } from "lucide-react";
import { usePathname } from "next/navigation";
import { useTranslations } from "next-intl";
import * as React from "react";

import { AppSidebar } from "@/components/layout/app-sidebar";
import { LocaleSwitcher } from "@/components/layout/locale-switcher";
import { ThemeToggle } from "@/components/theme-toggle";

/**
 * The sidebar, for screens too narrow to keep it open.
 *
 * A native modal `<dialog>`, which gives focus trapping and Escape without
 * code of our own. The language and theme controls live in it too, because
 * the top bar has no room for them on a phone.
 */
export function MobileNav() {
  const t = useTranslations("topbar");
  const pathname = usePathname();
  const ref = React.useRef<HTMLDialogElement>(null);
  const close = () => ref.current?.close();

  React.useEffect(close, [pathname]);

  // Turning a tablet sideways brings the sidebar back; the drawer must go.
  React.useEffect(() => {
    const wide = window.matchMedia("(min-width: 64rem)");
    wide.addEventListener("change", close);
    return () => wide.removeEventListener("change", close);
  }, []);

  return (
    <div className="lg:hidden">
      <button
        type="button"
        aria-label={t("menu")}
        aria-haspopup="dialog"
        onClick={() => ref.current?.showModal()}
        className="grid size-9 place-items-center rounded-[var(--radius-control)] text-fg-muted hover:bg-bg-subtle hover:text-fg"
      >
        <Menu aria-hidden className="size-5" />
      </button>

      <dialog
        ref={ref}
        aria-label={t("menu")}
        // A tap outside lands on the dialog itself; a tap on a link closes it
        // even when that link is the page already open.
        onClick={(event) => {
          const target = event.target as HTMLElement;
          if (target === ref.current || target.closest("a")) close();
        }}
        className="m-0 h-dvh max-h-none w-fit max-w-[85vw] border-0 bg-bg-subtle p-0 text-fg backdrop:bg-black/50 open:flex open:flex-col"
      >
        <button
          type="button"
          aria-label={t("closeMenu")}
          onClick={close}
          className="absolute right-2 top-3 grid size-9 place-items-center rounded-[var(--radius-control)] text-fg-muted hover:text-fg"
        >
          <X aria-hidden className="size-5" />
        </button>
        <div className="min-h-0 flex-1">
          <AppSidebar />
        </div>
        <div className="flex items-center justify-between gap-2 border-r border-t border-border px-3 py-3">
          <LocaleSwitcher />
          <ThemeToggle />
        </div>
      </dialog>
    </div>
  );
}
