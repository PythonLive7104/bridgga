"use client";

import { CheckCircle2, CircleSlash, History, Search, Tag } from "lucide-react";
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

function when(value: string | null): string {
  if (!value) return "-";
  return new Date(value).toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

function value(opportunity: Opportunity): string {
  if (opportunity.value_minor === null) return "not sized";
  return formatMoneyMinor(opportunity.value_minor, opportunity.currency);
}

function StateBadge({ opportunity }: { opportunity: Opportunity }) {
  if (opportunity.is_won) {
    return (
      <Badge tone="positive">
        <CheckCircle2 className="size-3" aria-hidden />
        Won
      </Badge>
    );
  }
  if (opportunity.is_lost) {
    return (
      <Badge tone="cold">
        <CircleSlash className="size-3" aria-hidden />
        Lost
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
  const history = useOpportunityHistory(id);

  if (history.isLoading) {
    return <div className="h-20 animate-pulse rounded-lg bg-bg-subtle" aria-busy />;
  }
  if (!history.data?.length) {
    return <p className="text-sm text-fg-subtle">No moves recorded.</p>;
  }

  return (
    <ol className="space-y-2">
      {history.data.map((move) => (
        <li key={move.id} className="flex flex-wrap items-baseline gap-x-2 text-sm">
          <span className="text-fg">
            {move.from_stage_name ? `${move.from_stage_name} → ` : "Opened in "}
            <span className="font-medium">{move.to_stage_name}</span>
          </span>
          <span className="text-xs text-fg-subtle">
            {when(move.at)} ·{" "}
            {move.by_email ?? (
              // Null is a machine, and the only machine path is a reply
              // opening the deal. Worth naming rather than showing a blank.
              <span title="A reply opened this deal">automatically</span>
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
        <h1 className="text-2xl font-semibold tracking-tight text-fg">Opportunities</h1>
        <p className="mt-1 text-sm text-fg-subtle">
          Every deal, with how it got where it is. {total} shown.
        </p>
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
            placeholder="Company, person or title"
            className="w-56"
            aria-label="Search opportunities"
          />
          <Button type="submit" variant="ghost" size="sm">
            <Search className="size-4" aria-hidden />
          </Button>
        </form>

        <span className="mx-1 h-5 w-px bg-border" aria-hidden />

        {[
          { label: "Open", value: true },
          { label: "Closed", value: false },
          { label: "All", value: undefined },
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
          aria-label="Filter by stage"
        >
          <option value="">Any stage</option>
          {stages.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
              {item.counts_as_qualified ? " (qualified)" : ""}
            </option>
          ))}
        </select>
      </div>

      {isLoading ? (
        <div className="h-64 animate-pulse rounded-xl bg-bg-subtle" aria-busy />
      ) : total === 0 ? (
        <EmptyState
          title={search || stage ? "Nothing matches that" : "No deals yet"}
          description={
            search || stage
              ? "Clear the filters to see the rest."
              : "A deal appears when somebody replies to a campaign, or when you add one by hand."
          }
        />
      ) : (
        <Card>
          <CardContent className="p-0">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs text-fg-subtle">
                  <th className="px-4 py-2.5 font-medium">Deal</th>
                  <th className="px-4 py-2.5 font-medium">Stage</th>
                  <th className="px-4 py-2.5 text-right font-medium">Value</th>
                  <th className="px-4 py-2.5 font-medium">Owner</th>
                  <th className="px-4 py-2.5 font-medium">Last activity</th>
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
                            "no contact"}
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
                            was qualified {when(opportunity.qualified_at)}
                          </p>
                        ) : null}
                      </td>
                      <td
                        className={cn(
                          "tabular px-4 py-3 text-right",
                          opportunity.value_minor === null ? "text-fg-subtle" : "text-fg",
                        )}
                      >
                        {value(opportunity)}
                      </td>
                      <td className="px-4 py-3 text-xs text-fg-muted">
                        {opportunity.owner_email ?? "unassigned"}
                      </td>
                      <td className="px-4 py-3 text-xs text-fg-muted">
                        {when(opportunity.last_activity_at)}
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
                          History
                        </Button>
                      </td>
                    </tr>
                    {expanded === opportunity.id ? (
                      <tr className="border-b border-border last:border-0">
                        <td colSpan={6} className="bg-bg-subtle px-4 py-3">
                          <div className="grid gap-4 lg:grid-cols-[1fr_auto]">
                            <div>
                              <p className="mb-2 text-xs font-medium uppercase tracking-wider text-fg-subtle">
                                How it got here
                              </p>
                              <History_ id={opportunity.id} />
                              {opportunity.close_reason ? (
                                <p className="mt-3 text-sm text-fg">
                                  <span className="text-fg-subtle">Reason: </span>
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
                                  Won
                                </Button>
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  loading={closeDeal.isPending}
                                  onClick={() => {
                                    // Asked for rather than required. A
                                    // mandatory field here produces four
                                    // hundred rows reading "n/a".
                                    const reason =
                                      window.prompt("Why was it lost?") ?? "";
                                    closeDeal.mutate({
                                      id: opportunity.id,
                                      won: false,
                                      reason,
                                    });
                                  }}
                                >
                                  <CircleSlash className="size-3.5" aria-hidden />
                                  Lost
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
          <CardTitle>What counts as qualified</CardTitle>
        </CardHeader>
        <CardContent className="pt-0 text-sm text-fg-subtle">
          {pipeline.data?.qualifies_anywhere ? (
            <p>
              Deals in{" "}
              <span className="text-fg">
                {stages
                  .filter((item) => item.counts_as_qualified)
                  .map((item) => item.name)
                  .join(", ")}
              </span>
              . The stage decides, not its name - rename them freely and the count follows
              the flag.
            </p>
          ) : (
            <p>
              No stage in this pipeline is marked as qualifying, so the qualified count
              has no source and is reported as unavailable rather than as zero.
            </p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
