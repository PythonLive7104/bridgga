"use client";

import {
  ArrowRight,
  CheckCircle2,
  CircleSlash,
  Clock,
  Loader2,
  Tag,
  TriangleAlert,
  User,
} from "lucide-react";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { StatTile } from "@/components/ui/stat-tile";
import type { BoardStage, Money, Opportunity } from "@/lib/api/types";
import {
  useBoard,
  useDefaultPipeline,
  useMoveOpportunity,
} from "@/lib/hooks/use-pipeline";
import { cn, formatMoneyMinor } from "@/lib/utils";

/**
 * The kanban (PRD section 44).
 *
 * Four decisions, and three of them are about what the screen refuses to say.
 *
 * **The headline is qualified opportunities and pipeline value, never a card
 * count.** Section 8.8 makes those two the only success metrics, and notes
 * that the largest number on a screen is the one the team optimises. A board
 * whose biggest figure was "47 deals" would be rewarding whoever created the
 * most cards.
 *
 * **Totals are per currency and never added together.** 400,000 NGN plus 400
 * USD is not 400,400 of anything (ADR 0005), so a mixed pipeline shows two
 * figures rather than one wrong one.
 *
 * **An unsized deal is not a deal worth nothing.** Cards with no figure are
 * counted and named beside the total, because a pipeline reported as worth
 * 2.4m when half of it has no number is a forecast built on a hole.
 *
 * **Empty columns stay.** A board that reshapes itself as the last card
 * leaves a stage is a board you cannot drag into.
 */

function money(items: Money[]): string {
  if (items.length === 0) return "";
  return items.map((item) => formatMoneyMinor(item.minor, item.currency)).join(" + ");
}

function OpportunityCard({
  opportunity,
  onPick,
  picked,
}: {
  opportunity: Opportunity;
  onPick: () => void;
  picked: boolean;
}) {
  return (
    <li>
      <button
        type="button"
        onClick={onPick}
        className={cn(
          "w-full rounded-lg border p-3 text-left transition",
          picked
            ? "border-accent bg-accent-subtle"
            : "border-border bg-surface hover:border-border-strong",
        )}
      >
        <p className="truncate text-sm font-medium text-fg">{opportunity.title}</p>
        {opportunity.person_name || opportunity.person_email ? (
          <p className="mt-0.5 flex items-center gap-1 truncate text-xs text-fg-subtle">
            <User className="size-3 shrink-0" aria-hidden />
            {opportunity.person_name || opportunity.person_email}
          </p>
        ) : null}

        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          {opportunity.value_minor !== null ? (
            <span className="tabular text-sm font-medium text-fg">
              {formatMoneyMinor(opportunity.value_minor, opportunity.currency)}
            </span>
          ) : (
            // Named, not shown as zero. "Not sized" and "worth nothing" are
            // opposite statements about a deal.
            <span className="text-xs text-fg-subtle">not sized</span>
          )}
          {opportunity.source === "reply" ? (
            <Badge tone="neutral" className="text-[10px]">
              replied
            </Badge>
          ) : null}
          {opportunity.open_tasks > 0 ? (
            <Badge tone="warm" className="text-[10px]">
              {opportunity.open_tasks} task{opportunity.open_tasks === 1 ? "" : "s"}
            </Badge>
          ) : null}
        </div>

        {opportunity.days_in_stage !== null && opportunity.days_in_stage >= 14 ? (
          <p className="mt-1.5 flex items-center gap-1 text-[11px] text-fg-subtle">
            <Clock className="size-3" aria-hidden />
            {opportunity.days_in_stage} days here
          </p>
        ) : null}
      </button>
    </li>
  );
}

function Column({
  stage,
  picked,
  onPick,
  onDropHere,
  moving,
}: {
  stage: BoardStage;
  picked: string | undefined;
  onPick: (id: string) => void;
  onDropHere: () => void;
  moving: boolean;
}) {
  const canDrop = Boolean(picked);
  return (
    <section className="flex w-64 shrink-0 flex-col">
      <header className="mb-2">
        <div className="flex items-center justify-between gap-2">
          <h2 className="flex items-center gap-1.5 truncate text-sm font-medium text-fg">
            {stage.name}
            {stage.counts_as_qualified ? (
              // The flag, not the name, is what makes a stage count towards
              // the product's headline metric.
              <Tag className="size-3 text-accent" aria-label="counts as qualified" />
            ) : null}
          </h2>
          <span className="tabular shrink-0 text-xs text-fg-subtle">{stage.count}</span>
        </div>
        <p className="tabular mt-0.5 h-4 text-xs text-fg-muted">
          {money(stage.value)}
          {stage.unsized > 0 ? (
            <span className="text-fg-subtle">
              {stage.value.length ? " · " : ""}
              {stage.unsized} unsized
            </span>
          ) : null}
        </p>
      </header>

      <div
        className={cn(
          "flex-1 rounded-xl border border-dashed p-2 transition",
          canDrop ? "border-accent/50 bg-accent-subtle/30" : "border-border",
        )}
      >
        {canDrop ? (
          <Button
            variant="ghost"
            size="sm"
            className="mb-2 w-full justify-center"
            loading={moving}
            onClick={onDropHere}
          >
            <ArrowRight className="size-3.5" aria-hidden />
            Move here
          </Button>
        ) : null}

        <ul className="space-y-2">
          {stage.opportunities.map((opportunity) => (
            <OpportunityCard
              key={opportunity.id}
              opportunity={opportunity}
              picked={picked === opportunity.id}
              onPick={() => onPick(opportunity.id)}
            />
          ))}
        </ul>

        {stage.count === 0 ? (
          // Kept rather than hidden: a stage you cannot drag into is a stage
          // nobody uses.
          <p className="px-1 py-6 text-center text-xs text-fg-subtle">
            {stage.description || "Nothing here"}
          </p>
        ) : null}

        {stage.count > stage.opportunities.length ? (
          <p className="mt-2 px-1 text-center text-[11px] text-fg-subtle">
            {stage.is_closed
              ? `${stage.count} closed in total`
              : `${stage.count - stage.opportunities.length} more`}
          </p>
        ) : null}
      </div>
    </section>
  );
}

export default function PipelinePage() {
  const pipeline = useDefaultPipeline();
  const [mine, setMine] = React.useState(false);
  const board = useBoard(pipeline.data?.id, { mine });
  const moveDeal = useMoveOpportunity();
  const [picked, setPicked] = React.useState<string>();

  const data = board.data;

  function move(stageId: string) {
    if (!picked) return;
    moveDeal.mutate(
      { id: picked, stage: stageId },
      { onSettled: () => setPicked(undefined) },
    );
  }

  if (pipeline.isLoading || board.isLoading) {
    return (
      <div className="mx-auto w-full max-w-7xl px-4 py-8">
        <div className="h-80 animate-pulse rounded-xl bg-bg-subtle" aria-busy />
      </div>
    );
  }

  if (pipeline.isError || board.isError || !data) {
    return (
      <div className="mx-auto w-full max-w-7xl px-4 py-8">
        <p className="text-sm text-negative">The pipeline could not be loaded.</p>
      </div>
    );
  }

  const totals = data.totals;
  const everything = data.stages.reduce((sum, stage) => sum + stage.count, 0);

  return (
    <div className="mx-auto w-full max-w-7xl px-4 py-8">
      <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-fg">
            {data.pipeline.name}
          </h1>
          <p className="mt-1 text-sm text-fg-subtle">
            Deals you are working. A reply opens one; everything after that is your call.
          </p>
        </div>
        <Button
          variant={mine ? "secondary" : "ghost"}
          size="sm"
          onClick={() => setMine((value) => !value)}
        >
          <User className="size-4" aria-hidden />
          {mine ? "Showing mine" : "Show only mine"}
        </Button>
      </header>

      {/* Section 8.8: qualified opportunities and value lead. The card count
          is present and is deliberately not the biggest number here. */}
      <div className="mb-5 grid gap-3 sm:grid-cols-3">
        <StatTile
          label="Qualified opportunities"
          value={
            data.pipeline.qualifies_anywhere ? String(totals.qualified) : "not measured"
          }
          hint={
            data.pipeline.qualifies_anywhere
              ? "Open deals in a stage you marked as qualifying"
              : "No stage in this pipeline is marked as qualifying"
          }
        />
        <StatTile
          label="Pipeline value"
          value={totals.measures_value ? money(totals.value) : "not sized"}
          hint={
            totals.measures_value
              ? totals.unsized > 0
                ? `${totals.unsized} open deal${totals.unsized === 1 ? "" : "s"} carry no figure`
                : "Every open deal has a figure"
              : "No open deal has a figure on it yet"
          }
        />
        <StatTile
          label="Open deals"
          value={String(totals.open)}
          hint="A count of cards, which is a diagnostic rather than a result"
        />
      </div>

      {picked ? (
        <p className="mb-3 flex items-center gap-2 rounded-lg border border-accent/40 bg-accent-subtle px-3 py-2 text-sm text-fg">
          <ArrowRight className="size-4 shrink-0 text-accent" aria-hidden />
          Pick the stage to move it to.
          <button
            type="button"
            className="ml-auto text-xs text-fg-subtle underline"
            onClick={() => setPicked(undefined)}
          >
            Cancel
          </button>
        </p>
      ) : null}

      {moveDeal.isError ? (
        <p className="mb-3 flex items-center gap-2 text-sm text-negative">
          <TriangleAlert className="size-4" aria-hidden />
          That move did not go through. Nothing was changed.
        </p>
      ) : null}

      {everything === 0 ? (
        <EmptyState
          title="No deals yet"
          description={
            "A deal appears here when somebody replies to a campaign, or when you " +
            "add one by hand. Being emailed is not a deal - that is the point of " +
            "keeping this board separate from your prospect list."
          }
        />
      ) : (
        <div className="flex gap-3 overflow-x-auto pb-4">
          {data.stages.map((stage) => (
            <Column
              key={stage.id}
              stage={stage}
              picked={picked}
              onPick={(id) => setPicked(id === picked ? undefined : id)}
              onDropHere={() => move(stage.id)}
              moving={moveDeal.isPending}
            />
          ))}
        </div>
      )}

      <Card className="mt-6">
        <CardContent className="flex flex-wrap items-center gap-x-6 gap-y-2 p-4 text-xs text-fg-subtle">
          <span className="flex items-center gap-1.5">
            <Tag className="size-3 text-accent" aria-hidden />
            marks a stage that counts as qualified
          </span>
          <span className="flex items-center gap-1.5">
            <CheckCircle2 className="size-3 text-positive" aria-hidden />
            won
          </span>
          <span className="flex items-center gap-1.5">
            <CircleSlash className="size-3" aria-hidden />
            lost
          </span>
          <span className="flex items-center gap-1.5">
            <Loader2 className="size-3" aria-hidden />
            Totals are per currency. They are never added across currencies.
          </span>
        </CardContent>
      </Card>
    </div>
  );
}
