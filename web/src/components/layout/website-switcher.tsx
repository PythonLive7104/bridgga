"use client";

import { Check, ChevronsUpDown, Globe2, Plus, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";

import { Button } from "@/components/ui/button";
import {
  useAddWebsite,
  useRemoveWebsite,
  useSwitchWebsite,
  useWebsites,
  websiteErrorMessage,
  type Website,
} from "@/lib/hooks/use-websites";
import { useSession } from "@/lib/hooks/use-session";

function label(site: Website, fallback: string): string {
  try {
    return new URL(site.website).hostname.replace(/^www\./, "");
  } catch {
    return site.website || fallback;
  }
}

/**
 * Which of the workspace's websites the product is working on.
 *
 * Switching changes the company profile, ICPs and markets shown everywhere,
 * because they belong to the website. Adding switches to the new one and
 * opens the company page so it can be read.
 */
export function WebsiteSwitcher() {
  const t = useTranslations("websiteSwitcher");
  const name = (site: Website) => label(site, t("newWebsite"));
  const router = useRouter();
  const { can } = useSession();
  const { websites, active, limit, planName, atLimit } = useWebsites();
  const add = useAddWebsite();
  const swap = useSwitchWebsite();
  const remove = useRemoveWebsite();

  const [open, setOpen] = React.useState(false);
  const [adding, setAdding] = React.useState(false);
  const [url, setUrl] = React.useState("");
  const [error, setError] = React.useState("");
  const rootRef = React.useRef<HTMLDivElement>(null);

  const canManage = can("company_profile.manage");

  React.useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  if (!active) return null;

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    setError("");
    add.mutate(url, {
      onSuccess: () => {
        setUrl("");
        setAdding(false);
        setOpen(false);
        router.push("/company-profile");
      },
      onError: (e) => setError(websiteErrorMessage(e)),
    });
  };

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-2 rounded-[var(--radius-control)] border border-border px-2.5 py-1.5 text-sm text-fg transition-colors hover:bg-bg-subtle"
      >
        <Globe2 className="size-4 text-fg-muted" />
        <span className="max-w-40 truncate">{name(active)}</span>
        <ChevronsUpDown className="size-3.5 text-fg-muted" />
      </button>

      {open ? (
        <div className="absolute left-0 top-full z-30 mt-1 w-72 rounded-lg border border-border bg-bg p-1 shadow-lg">
          <p className="px-2 py-1.5 text-xs font-medium uppercase tracking-wider text-fg-subtle">
            {t("inWorkspace")}
            <span className="float-right normal-case tracking-normal">
              {t("countOf", { count: websites.length, limit: limit ?? t("unlimited") })}
            </span>
          </p>
          <ul role="listbox">
            {websites.map((site) => (
              <li key={site.id} className="group flex items-center">
                <button
                  type="button"
                  role="option"
                  aria-selected={site.is_active}
                  disabled={swap.isPending}
                  onClick={() => {
                    if (!site.is_active) swap.mutate(site.id);
                    setOpen(false);
                  }}
                  className="flex min-w-0 flex-1 items-center gap-2 rounded px-2 py-2 text-left text-sm text-fg hover:bg-bg-subtle"
                >
                  <Check
                    className={site.is_active ? "size-4 text-accent" : "size-4 opacity-0"}
                  />
                  <span className="min-w-0">
                    <span className="block truncate">{name(site)}</span>
                    {site.company_name ? (
                      <span className="block truncate text-xs text-fg-muted">
                        {site.company_name}
                      </span>
                    ) : null}
                  </span>
                </button>
                {canManage && websites.length > 1 ? (
                  <button
                    type="button"
                    aria-label={t("removeAria", { site: name(site) })}
                    onClick={() => {
                      if (window.confirm(t("confirmRemove", { site: name(site) }))) {
                        remove.mutate(site.id, {
                          onError: (e) => setError(websiteErrorMessage(e)),
                        });
                      }
                    }}
                    className="mr-1 grid size-7 place-items-center rounded text-fg-muted opacity-0 hover:bg-bg-subtle hover:text-negative focus:opacity-100 group-hover:opacity-100"
                  >
                    <Trash2 className="size-3.5" />
                  </button>
                ) : null}
              </li>
            ))}
          </ul>

          {canManage ? (
            <div className="mt-1 border-t border-border p-1">
              {atLimit ? (
                <p className="p-2 text-xs text-fg-muted">
                  {t("atLimit", { plan: planName ?? "", count: limit ?? 0 })}{" "}
                  <Link href="/billing" className="text-accent underline">
                    {t("upgrade")}
                  </Link>
                  .
                </p>
              ) : adding ? (
                <form onSubmit={submit} className="space-y-2 p-1">
                  <input
                    autoFocus
                    value={url}
                    onChange={(e) => setUrl(e.target.value)}
                    placeholder={t("placeholder")}
                    aria-label={t("addressAria")}
                    className="h-9 w-full rounded-[var(--radius-control)] border border-border bg-bg px-2 text-sm text-fg"
                  />
                  <div className="flex gap-2">
                    <Button
                      type="submit"
                      size="sm"
                      disabled={add.isPending || !url.trim()}
                    >
                      {add.isPending ? t("adding") : t("add")}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        setAdding(false);
                        setError("");
                      }}
                    >
                      {t("cancel")}
                    </Button>
                  </div>
                </form>
              ) : (
                <button
                  type="button"
                  onClick={() => setAdding(true)}
                  className="flex w-full items-center gap-2 rounded px-2 py-2 text-sm text-fg hover:bg-bg-subtle"
                >
                  <Plus className="size-4" /> {t("addOne")}
                </button>
              )}
              {error ? <p className="px-2 pb-1 text-xs text-negative">{error}</p> : null}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
