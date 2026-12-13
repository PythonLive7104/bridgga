"use client";

import { Bookmark, ChevronDown, Mail, MailX, Radar, Search, X } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";

import { FindProspects } from "@/components/prospects/find-prospects";
import { ResearchPanel } from "@/components/prospects/research-panel";
import { ScorePanel } from "@/components/prospects/score-panel";
import { WeightsEditor } from "@/components/prospects/weights-editor";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import Link from "next/link";

import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import type { Prospect } from "@/lib/api/types";
import {
  useProspectFacets,
  useProspects,
  useSavedSearches,
  type ProspectQuery,
} from "@/lib/hooks/use-prospects";
import { useSession } from "@/lib/hooks/use-session";
import { cn, scoreBand } from "@/lib/utils";

/**
 * The prospect table (PRD section 117), over the section 29 filter set.
 *
 * Two decisions shape it.
 *
 * **The signal column shows the signal, not a count.** "3 signals" tells a rep
 * nothing they can act on; "Hiring fleet supervisors, 2 days ago" is the
 * reason to open the row. The evidence is the product (section 58), and
 * hiding it behind a number throws that away to save a few pixels.
 *
 * **Contactability is shown, not implied.** A row whose only address bounced
 * looks identical to a good one until somebody tries to send, so the state is
 * on the row where it changes what a person does next.
 */

const DEBOUNCE_MS = 250;

type Translate = ReturnType<typeof useTranslations>;

function timeAgo(value: string | null, t: Translate): string {
  if (!value) return "";
  const days = Math.floor((Date.now() - new Date(value).getTime()) / 86_400_000);
  if (days <= 0) return t("today");
  if (days === 1) return t("yesterday");
  if (days < 30) return t("daysAgo", { count: days });
  const months = Math.floor(days / 30);
  return months === 1 ? t("lastMonth") : t("monthsAgo", { count: months });
}

function SignalCell({ prospect }: { prospect: Prospect }) {
  const t = useTranslations("prospects");
  const ts = useTranslations("signalType");
  const [first, ...rest] = prospect.signals;
  if (!first) return <span className="text-sm text-fg-subtle">&mdash;</span>;

  // `occurred_at` is null for most signals -- a careers page says a role is
  // open, not when it was posted -- so the detection date is the fallback
  // rather than showing a row with no date at all.
  const observed = first.occurred_at ?? first.detected_at;

  return (
    <div className="min-w-0">
      <div className="flex items-center gap-1.5">
        <Radar aria-hidden className="size-3.5 shrink-0 text-accent" />
        <span className="truncate text-sm text-fg">{first.title}</span>
      </div>
      <p className="mt-0.5 text-xs text-fg-subtle">
        {ts.has(first.signal_type)
          ? ts(first.signal_type)
          : first.signal_type.replace(/_/g, " ")}
        {observed ? ` · ${timeAgo(observed, t)}` : null}
        {first.evidence_count
          ? ` · ${t("sources", { count: first.evidence_count })}`
          : null}
        {rest.length ? ` · ${t("more", { count: rest.length })}` : null}
      </p>
    </div>
  );
}

function ContactCell({ prospect }: { prospect: Prospect }) {
  const t = useTranslations("prospects");
  const contact = prospect.contact;
  if (!contact) {
    return <span className="text-sm text-fg-subtle">{t("noContact")}</span>;
  }

  return (
    <div className="min-w-0">
      <p className="truncate text-sm text-fg">{contact.name}</p>
      <p className="flex items-center gap-1 text-xs text-fg-subtle">
        {contact.contactable ? (
          <Mail aria-hidden className="size-3" />
        ) : (
          <MailX aria-hidden className="size-3 text-negative" />
        )}
        <span className="truncate">{contact.job_title || contact.email_status}</span>
      </p>
    </div>
  );
}

function ScoreCell({ prospect }: { prospect: Prospect }) {
  const t = useTranslations("prospects");
  const lead = prospect.lead;
  if (!lead) return <span className="text-sm text-fg-subtle">&mdash;</span>;

  return (
    <div className="min-w-0">
      {/* The number is always present beside the colour, so the cell still
          reads correctly in monochrome and for colour-blind users
          (PRD section 112). */}
      <Badge tone={scoreBand(lead.score)} className="tabular">
        {lead.score}
        <span className="opacity-70">/100</span>
      </Badge>
      {lead.confidence !== null && lead.confidence !== undefined ? (
        // Shown on the row, not just in the panel: 82 at 40% confidence and
        // 82 at 90% are different claims, and sorting by score alone hides
        // which one you are looking at.
        <p className="mt-0.5 text-xs text-fg-subtle">
          {t("confidence", { value: lead.confidence })}
        </p>
      ) : null}
    </div>
  );
}

function FilterChips({
  label,
  options,
  selected,
  onToggle,
}: {
  label: string;
  options: { value: string; count: number }[];
  selected: string[];
  onToggle: (value: string) => void;
}) {
  if (!options.length) return null;

  return (
    <div className="space-y-1.5">
      <p className="text-xs font-medium uppercase tracking-wide text-fg-subtle">
        {label}
      </p>
      <div className="flex flex-wrap gap-1.5">
        {options.map((option) => {
          const active = selected.includes(option.value);
          return (
            <button
              key={option.value}
              type="button"
              onClick={() => onToggle(option.value)}
              aria-pressed={active}
              className={cn(
                "rounded-full border px-2.5 py-1 text-xs transition-colors",
                active
                  ? "border-accent bg-accent text-accent-fg"
                  : "border-border text-fg-muted hover:border-border-strong",
              )}
            >
              {option.value}
              <span className={cn("ml-1", active ? "opacity-80" : "text-fg-subtle")}>
                {option.count}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

export default function ProspectsPage() {
  const t = useTranslations("prospects");
  const tl = useTranslations();
  const { can } = useSession();
  const [text, setText] = React.useState("");
  const [query, setQuery] = React.useState<ProspectQuery>({});
  // One open explanation at a time. The payload is several times the size of
  // the row it explains, so fifty of them would be fetched for nothing.
  const [explaining, setExplaining] = React.useState<string | null>(null);
  const facets = useProspectFacets();
  const { prospects, isLoading, isFetching, data } = useProspects(query);
  const { searches, save } = useSavedSearches();

  const canManage = can("prospect.manage");

  // Debounced, so a search is one request per pause rather than one per
  // keystroke -- the difference between a responsive table and a hot database.
  React.useEffect(() => {
    const timer = setTimeout(
      () => setQuery((current) => ({ ...current, q: text || undefined })),
      DEBOUNCE_MS,
    );
    return () => clearTimeout(timer);
  }, [text]);

  const toggle = (key: "country" | "industry" | "employee_range") => (value: string) =>
    setQuery((current) => {
      const existing = current[key] ?? [];
      const next = existing.includes(value)
        ? existing.filter((item) => item !== value)
        : [...existing, value];
      return { ...current, [key]: next.length ? next : undefined };
    });

  const activeFilters =
    (query.country?.length ?? 0) +
    (query.industry?.length ?? 0) +
    (query.employee_range?.length ?? 0) +
    (query.contactable ? 1 : 0);

  const total = data?.results.length ?? 0;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-fg">{t("title")}</h1>
          <p className="mt-1 text-sm text-fg-muted">{t("subtitle")}</p>
        </div>
        {canManage ? (
          <div className="flex flex-wrap items-start gap-2">
            <FindProspects />
            <Link href="/prospects/import">
              <Button variant="secondary">{t("import")}</Button>
            </Link>
          </div>
        ) : null}
        {canManage && (query.q || activeFilters) ? (
          <Button
            variant="secondary"
            onClick={() => {
              const name = window.prompt(t("namePrompt"));
              if (name) save.mutate({ name, filters: query, is_shared: true });
            }}
            loading={save.isPending}
          >
            <Bookmark aria-hidden className="size-4" />
            {t("saveSearch")}
          </Button>
        ) : null}
      </header>

      <div className="grid gap-6 lg:grid-cols-[16rem_minmax(0,1fr)]">
        <aside className="space-y-5">
          <Input
            label={t("search")}
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder={t("searchPlaceholder")}
            aria-label={t("searchAria")}
          />

          <label className="flex items-center gap-2 text-sm text-fg-muted">
            <input
              type="checkbox"
              checked={Boolean(query.contactable)}
              onChange={(event) =>
                setQuery((current) => ({
                  ...current,
                  contactable: event.target.checked || undefined,
                }))
              }
              className="size-4 rounded border-border accent-[var(--accent)]"
            />
            {t("reachable")}
          </label>

          <FilterChips
            label={t("country")}
            options={facets.data?.countries ?? []}
            selected={query.country ?? []}
            onToggle={toggle("country")}
          />
          <FilterChips
            label={t("industry")}
            options={facets.data?.industries ?? []}
            selected={query.industry ?? []}
            onToggle={toggle("industry")}
          />
          <FilterChips
            label={t("size")}
            options={facets.data?.employee_ranges ?? []}
            selected={query.employee_range ?? []}
            onToggle={toggle("employee_range")}
          />

          {activeFilters || query.q ? (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setText("");
                setQuery({});
              }}
            >
              <X aria-hidden className="size-3.5" />
              {t("clear")}
            </Button>
          ) : null}

          <WeightsEditor canManage={canManage} />

          {searches.length ? (
            <div className="space-y-1.5 border-t border-border pt-4">
              <p className="text-xs font-medium uppercase tracking-wide text-fg-subtle">
                {t("saved")}
              </p>
              <ul className="space-y-1">
                {searches.map((saved) => (
                  <li key={saved.id}>
                    <button
                      type="button"
                      onClick={() => setQuery(saved.filters as ProspectQuery)}
                      className="text-sm text-fg-muted underline-offset-2 hover:text-fg hover:underline"
                    >
                      {saved.name}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </aside>

        <div className="min-w-0 space-y-3">
          <p className="text-sm text-fg-subtle" aria-live="polite">
            {isLoading ? t("searching") : t("count", { count: total })}
            {isFetching && !isLoading ? t("updating") : null}
          </p>

          {!isLoading && total === 0 ? (
            <EmptyState
              title={t("emptyTitle")}
              description={t("emptyBody")}
              action={
                <div className="flex gap-2">
                  <Button variant="secondary" onClick={() => setQuery({})}>
                    {t("clear")}
                  </Button>
                  {canManage ? (
                    <Link href="/prospects/import">
                      <Button>{t("import")}</Button>
                    </Link>
                  ) : null}
                </div>
              }
            />
          ) : (
            <Card>
              <CardContent className="p-0">
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[56rem] text-left">
                    <caption className="sr-only">{t("tableCaption")}</caption>
                    <thead>
                      <tr className="border-b border-border text-xs uppercase tracking-wide text-fg-subtle">
                        <th scope="col" className="px-4 py-3 font-medium">
                          {t("company")}
                        </th>
                        <th scope="col" className="px-4 py-3 font-medium">
                          {t("score")}
                        </th>
                        <th scope="col" className="px-4 py-3 font-medium">
                          {t("contact")}
                        </th>
                        <th scope="col" className="px-4 py-3 font-medium">
                          {t("location")}
                        </th>
                        <th scope="col" className="px-4 py-3 font-medium">
                          {t("signal")}
                        </th>
                        <th scope="col" className="px-4 py-3 font-medium">
                          {t("status")}
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {prospects.map((prospect) => (
                        <React.Fragment key={prospect.id}>
                          <tr className="border-b border-border/60 last:border-0 hover:bg-bg-subtle/60">
                            <td className="max-w-xs px-4 py-3">
                              <p className="truncate font-medium text-fg">
                                {prospect.name}
                              </p>
                              <p className="truncate text-xs text-fg-subtle">
                                {prospect.industry || prospect.domain}
                              </p>
                              {prospect.reason?.sentence ? (
                                // Two lines rather than truncated to one:
                                // this is the sentence the rep will actually
                                // use, and a half-shown reason is one nobody
                                // trusts (PRD section 35).
                                <p className="mt-1 line-clamp-2 text-xs text-fg-muted">
                                  {prospect.reason.sentence}
                                </p>
                              ) : null}
                            </td>
                            <td className="px-4 py-3">
                              <button
                                type="button"
                                onClick={() =>
                                  setExplaining((current) =>
                                    current === prospect.id ? null : prospect.id,
                                  )
                                }
                                aria-expanded={explaining === prospect.id}
                                className="flex items-center gap-1 text-left"
                              >
                                <ScoreCell prospect={prospect} />
                                <ChevronDown
                                  aria-hidden
                                  className={cn(
                                    "size-3.5 shrink-0 text-fg-subtle transition-transform",
                                    explaining === prospect.id && "rotate-180",
                                  )}
                                />
                                <span className="sr-only">
                                  {t("explain", { name: prospect.name })}
                                </span>
                              </button>
                            </td>
                            <td className="max-w-xs px-4 py-3">
                              <ContactCell prospect={prospect} />
                            </td>
                            <td className="px-4 py-3 text-sm text-fg-muted">
                              {[prospect.city, prospect.country]
                                .filter(Boolean)
                                .join(", ") || "—"}
                            </td>
                            <td className="max-w-sm px-4 py-3">
                              <SignalCell prospect={prospect} />
                            </td>
                            <td className="px-4 py-3">
                              <span className="text-sm text-fg-muted">
                                {prospect.lead
                                  ? tl.has(`leadStatus.${prospect.lead.status}`)
                                    ? tl(`leadStatus.${prospect.lead.status}`)
                                    : prospect.lead.status
                                  : t("notLead")}
                              </span>
                              {prospect.is_stale ? (
                                <p
                                  className="text-xs text-signal-warm"
                                  title={t("staleTitle")}
                                >
                                  {t("stale")}
                                </p>
                              ) : null}
                            </td>
                          </tr>
                          {explaining === prospect.id ? (
                            <tr className="border-b border-border/60 bg-bg-subtle/40">
                              <td colSpan={6}>
                                <ScorePanel prospectId={prospect.id} />
                                <div className="border-t border-border p-4">
                                  <ResearchPanel
                                    prospectId={prospect.id}
                                    canManage={canManage}
                                  />
                                </div>
                              </td>
                            </tr>
                          ) : null}
                        </React.Fragment>
                      ))}
                    </tbody>
                  </table>
                </div>
              </CardContent>
            </Card>
          )}

          {data?.search_backend === "substring" ? (
            <p className="flex items-center gap-1.5 text-xs text-fg-subtle">
              <Search aria-hidden className="size-3" />
              {/* Stated rather than hidden: ranked results need Postgres, and a
                  developer comparing local and deployed results should know. */}
              {t("substring")}
            </p>
          ) : null}
        </div>
      </div>
    </div>
  );
}
