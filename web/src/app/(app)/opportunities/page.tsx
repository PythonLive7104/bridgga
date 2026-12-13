"use client";

import { CheckCircle2, CircleSlash, History, Search, Tag } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import type { Opportunity } from "@/lib/api/types";
import {
  useCloseOpportunity,
  useDefaultPipeline,
  useOpportunities,
  useOpportunityHistory,
} from "@/lib/hooks/use-pipeline";
import { cn, formatMoneyMinor } from "@/lib/utils";

/**
 * The table view (PRD section 44).
 *
 * The board answers "where is everything?". This answers "what is going on
 * with this one?", which is a different job: it sorts, it filters down to
 * one stage or one source, and it shows the history of a deal -- who moved
 * it, when, and what they said about it.
 *
 * **The history is the reason this page is not just a list.** Where a deal
 * sits is one row in a database; how it got there is the thing a sales
 * manager actually asks about, and it cannot be reconstructed later. Every
 * move is recorded at the time, and a null mover means a machine did it --
 * which only ever happens on the first entry, when a reply opened the deal.
 */

function when(value: string | null, locale: string): string {
  if (!value) return "-";
  return new Date(value).toLocaleDateString(locale, {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

function value(opportunity: Opportunity, notSized: string): string {
  if (opportunity.value_minor === null) return notSized;
  return formatMoneyMinor(opportunity.value_minor, opportunity.currency);
}

function StateBadge({ opportunity }: { opportunity: Opportunity }) {
  const t = useTranslations("opportunitiesPage");
  if (opportunity.is_won) {
    return (
      <Badge tone="positive">
        <CheckCircle2 className="size-3" aria-hidden />
        {t("won")}
      </Badge>
    );
  }
  if (opportunity.is_lost) {
    return (
      <Badge tone="cold">
        <CircleSlash className="size-3" aria-hidden />
        {t("lost")}
      </Badge>
    );
  }
  return (
    <Badge tone={opportunity.is_qualified_now ? "accent" : "neutral"}>
      {opportunity.is_qualified_now ? <Tag className="size-3" aria-hidden /> : null}
      {opportunity.stage_name}
    </Badge>
  );
}

function History_({ id }: { id: string }) {
  const t = useTranslations("opportunitiesPage");
  const locale = useLocale();
  const history = useOpportunityHistory(id);

  if (history.isLoading) {
    return <div className="h-20 animate-pulse rounded-lg bg-bg-subtle" aria-busy />;
  }
  if (!history.data?.length) {
    return <p className="text-sm text-fg-subtle">{t("noMoves")}</p>;
  }

  return (
    <ol className="space-y-2">
      {history.data.map((move) => (
        <li key={move.id} className="flex flex-wrap items-baseline gap-x-2 text-sm">
          <span className="text-fg">
            {move.from_stage_name ? `${move.from_stage_name} → ` : `${t("openedIn")} `}
            <span className="font-medium">{move.to_stage_name}</span>
          </span>
          <span className="text-xs text-fg-subtle">
            {when(move.at, locale)} ·{" "}
            {move.by_email ?? (
              // Null is a machine, and the only machine path is a reply
              // opening the deal. Worth naming rather than showing a blank.
              <span title={t("autoTitle")}>{t("automatically")}</span>
            )}
          </span>
          {move.note ? (
            <span className="w-full text-xs text-fg-muted">{move.note}</span>
          ) : null}
        </li>
      ))}
    </ol>
  );
}

export default function OpportunitiesPage() {
  const t = useTranslations("opportunitiesPage");
  const locale = useLocale();
  const pipeline = useDefaultPipeline();
  const [stage, setStage] = React.useState<string>();
  const [open, setOpen] = React.useState<boolean | undefined>(true);
  const [search, setSearch] = React.useState("");
  const [typed, setTyped] = React.useState("");
  const [expanded, setExpanded] = React.useState<string>();

  const { opportunities, total, isLoading } = useOpportunities({
    stage,
    open,
    search,
  });
  const closeDeal = useCloseOpportunity();

  const stages = pipeline.data?.stages ?? [];

  return (
    <div className="mx-auto w-full max-w-6xl px-4 py-8">
      <header className="mb-5">
        <h1 className="text-2xl font-semibold tracking-tight text-fg">{t("title")}</h1>
        <p className="mt-1 text-sm text-fg-subtle">{t("intro", { total })}</p>
      </header>

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <form
          className="flex items-center gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            setSearch(typed);
          }}
        >
          <Input
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            placeholder={t("searchPlaceholder")}
            className="w-56"
            aria-label={t("searchAria")}
          />
          <Button type="submit" variant="ghost" size="sm">
            <Search className="size-4" aria-hidden />
          </Button>
        </form>

        <span className="mx-1 h-5 w-px bg-border" aria-hidden />

        {[
          { label: t("open"), value: true },
          { label: t("closed"), value: false },
          { label: t("all"), value: undefined },
        ].map((option) => (
          <button
            key={option.label}
            type="button"
            onClick={() => setOpen(option.value)}
            className={cn(
              "rounded-full border px-3 py-1 text-xs transition",
              open === option.value
                ? "border-accent bg-accent-subtle text-accent"
                : "border-border text-fg-muted hover:border-border-strong",
            )}
          >
            {option.label}
          </button>
        ))}

        <select
          value={stage ?? ""}
          onChange={(event) => setStage(event.target.value || undefined)}
          className="rounded-full border border-border bg-surface px-3 py-1 text-xs text-fg-muted"
          aria-label={t("filterStage")}
        >
          <option value="">{t("anyStage")}</option>
          {stages.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
              {item.counts_as_qualified ? t("qualifiedSuffix") : ""}
            </option>
          ))}
        </select>
      </div>

      {isLoading ? (
        <div className="h-64 animate-pulse rounded-xl bg-bg-subtle" aria-busy />
      ) : total === 0 ? (
        <EmptyState
          title={search || stage ? t("noMatch") : t("emptyTitle")}
          description={search || stage ? t("clearFilters") : t("emptyBody")}
        />
      ) : (
        <Card>
          <CardContent className="p-0">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs text-fg-subtle">
                  <th className="px-4 py-2.5 font-medium">{t("colDeal")}</th>
                  <th className="px-4 py-2.5 font-medium">{t("colStage")}</th>
                  <th className="px-4 py-2.5 text-right font-medium">{t("colValue")}</th>
                  <th className="px-4 py-2.5 font-medium">{t("colOwner")}</th>
                  <th className="px-4 py-2.5 font-medium">{t("colActivity")}</th>
                  <th className="px-4 py-2.5" />
                </tr>
              </thead>
              <tbody>
                {opportunities.map((opportunity) => (
                  <React.Fragment key={opportunity.id}>
                    <tr className="border-b border-border last:border-0">
                      <td className="px-4 py-3">
                        <p className="font-medium text-fg">{opportunity.title}</p>
                        <p className="text-xs text-fg-subtle">
                          {opportunity.person_name ||
                            opportunity.person_email ||
                            t("noContact")}
                          {opportunity.campaign_name
                            ? ` · ${opportunity.campaign_name}`
                            : ""}
                        </p>
                      </td>
                      <td className="px-4 py-3">
                        <StateBadge opportunity={opportunity} />
                        {/* Ever qualified is a different fact from qualified
                            now, and a deal that went backwards should not
                            look as though it was never qualified. */}
                        {opportunity.was_ever_qualified &&
                        !opportunity.is_qualified_now &&
                        opportunity.is_open ? (
                          <p className="mt-1 text-[11px] text-fg-subtle">
                            {t("wasQualified", {
                              date: when(opportunity.qualified_at, locale),
                            })}
                          </p>
                        ) : null}
                      </td>
                      <td
                        className={cn(
                          "tabular px-4 py-3 text-right",
                          opportunity.value_minor === null ? "text-fg-subtle" : "text-fg",
                        )}
                      >
                        {value(opportunity, t("notSized"))}
                      </td>
                      <td className="px-4 py-3 text-xs text-fg-muted">
                        {opportunity.owner_email ?? t("unassigned")}
                      </td>
                      <td className="px-4 py-3 text-xs text-fg-muted">
                        {when(opportunity.last_activity_at, locale)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() =>
                            setExpanded(
                              expanded === opportunity.id ? undefined : opportunity.id,
                            )
                          }
                        >
                          <History className="size-3.5" aria-hidden />
                          {t("history")}
                        </Button>
                      </td>
                    </tr>
                    {expanded === opportunity.id ? (
                      <tr className="border-b border-border last:border-0">
                        <td colSpan={6} className="bg-bg-subtle px-4 py-3">
                          <div className="grid gap-4 lg:grid-cols-[1fr_auto]">
                            <div>
                              <p className="mb-2 text-xs font-medium uppercase tracking-wider text-fg-subtle">
                                {t("howItGotHere")}
                              </p>
                              <History_ id={opportunity.id} />
                              {opportunity.close_reason ? (
                                <p className="mt-3 text-sm text-fg">
                                  <span className="text-fg-subtle">{t("reason")} </span>
                                  {opportunity.close_reason}
                                </p>
                              ) : null}
                            </div>
                            {opportunity.is_open ? (
                              <div className="flex items-start gap-2">
                                <Button
                                  variant="secondary"
                                  size="sm"
                                  loading={closeDeal.isPending}
                                  onClick={() =>
                                    closeDeal.mutate({ id: opportunity.id, won: true })
                                  }
                                >
                                  <CheckCircle2 className="size-3.5" aria-hidden />
                                  {t("won")}
                                </Button>
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  loading={closeDeal.isPending}
                                  onClick={() => {
                                    // Asked for rather than required. A
                                    // mandatory field here produces four
                                    // hundred rows reading "n/a".
                                    const reason = window.prompt(t("whyLost")) ?? "";
                                    closeDeal.mutate({
                                      id: opportunity.id,
                                      won: false,
                                      reason,
                                    });
                                  }}
                                >
                                  <CircleSlash className="size-3.5" aria-hidden />
                                  {t("lost")}
                                </Button>
                              </div>
                            ) : null}
                          </div>
                        </td>
                      </tr>
                    ) : null}
                  </React.Fragment>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      )}

      <Card className="mt-5">
        <CardHeader>
          <CardTitle>{t("qualifiedCardTitle")}</CardTitle>
        </CardHeader>
        <CardContent className="pt-0 text-sm text-fg-subtle">
          {pipeline.data?.qualifies_anywhere ? (
            <p>
              {t.rich("qualifiedStages", {
                stages: stages
                  .filter((item) => item.counts_as_qualified)
                  .map((item) => item.name)
                  .join(", "),
                b: (chunks) => <span className="text-fg">{chunks}</span>,
              })}
            </p>
          ) : (
            <p>{t("qualifiedNone")}</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
