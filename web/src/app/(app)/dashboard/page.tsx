"use client";

import { ArrowRight, Check, CircleDashed, EyeOff, Info, Minus } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { StatTile } from "@/components/ui/stat-tile";
import type { FunnelStep, Metric } from "@/lib/api/types";
import { useDashboard } from "@/lib/hooks/use-analytics";
import { useSession } from "@/lib/hooks/use-session";
import { cn, formatMoneyMinor } from "@/lib/utils";

/**
 * The dashboard (PRD sections 116, 89 and 8.8).
 *
 * **The top row is outcomes, in the PRD's order, and the server decides
 * what goes in it.** Customers, pipeline, revenue, meetings. Message volume
 * and reply counts are real numbers and they are not here: section 8.8 is
 * explicit that the largest figure on a screen is the one a team chases, so
 * a dashboard led by "4,210 sent" trains people to send more mail.
 *
 * **Unavailable is not zero.** Every metric with no source is shown in its
 * own block with the reason. Until this phase the funnel was a hardcoded
 * list of step names with nothing behind it — a tester could not tell
 * whether they had done the step, whether the product could see it, or
 * whether the feature existed. Now each step is reached, not reached, or
 * unmeasurable, and the three look different.
 *
 * **The funnel says what to do next.** One step, with a sentence and a link.
 * Steps after it are not failures; colouring them red teaches people to
 * ignore the colour.
 */

type Translate = ReturnType<typeof useTranslations>;

function metricValue(metric: Metric, t: Translate): string {
  if (metric.state === "unavailable") return t("dashboard.notMeasured");
  if (metric.amounts.length > 0) {
    return metric.amounts
      .map((item) => formatMoneyMinor(item.minor, item.currency))
      .join(" + ");
  }
  if (metric.value === null) return t("dashboard.notMeasured");
  return metric.unit === "%" ? `${metric.value}%` : String(metric.value);
}

/** The server's English wording is the fallback for a key with no translation. */
function known(t: Translate, group: string, key: string, fallback: string): string {
  const path = `${group}.${key}`;
  return t.has(path) ? t(path) : fallback;
}

function StepRow({ step }: { step: FunnelStep }) {
  const t = useTranslations();
  const icon =
    step.state === "reached" ? (
      <Check className="size-4 shrink-0 text-positive" aria-hidden />
    ) : step.state === "unmeasurable" ? (
      <EyeOff className="size-4 shrink-0 text-fg-subtle" aria-hidden />
    ) : (
      <CircleDashed className="size-4 shrink-0 text-fg-subtle" aria-hidden />
    );

  return (
    <li className="flex items-start gap-2.5 py-1.5">
      {icon}
      <div className="min-w-0">
        <p
          className={cn(
            "text-sm",
            step.state === "reached" ? "text-fg" : "text-fg-muted",
            step.state === "unmeasurable" && "text-fg-subtle",
          )}
        >
          {known(t, "funnel", step.key, step.label)}
          {/* Back-filled rather than observed. Somebody debugging their own
              funnel needs to know which it is. */}
          {step.inferred ? (
            <span className="ml-1.5 text-xs text-fg-subtle">
              {t("dashboard.implied")}
            </span>
          ) : null}
        </p>
        {step.note ? <p className="text-xs text-fg-subtle">{step.note}</p> : null}
      </div>
    </li>
  );
}

export default function DashboardPage() {
  const t = useTranslations();
  const { needsOnboarding, isLoading: sessionLoading } = useSession();
  const dashboard = useDashboard();

  if (sessionLoading) {
    return (
      <div className="space-y-4" aria-busy>
        <div className="h-8 w-56 animate-pulse rounded bg-bg-subtle" />
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {Array.from({ length: 4 }).map((_, index) => (
            <div
              key={index}
              className="h-28 animate-pulse rounded-[var(--radius-card)] bg-bg-subtle"
            />
          ))}
        </div>
      </div>
    );
  }

  if (needsOnboarding) {
    return (
      <EmptyState
        className="mt-10"
        title={t("dashboard.createOrg")}
        description={t("dashboard.createOrgBody")}
        action={
          <Link
            href="/onboarding"
            className="inline-flex h-10 items-center rounded-[var(--radius-control)] bg-accent px-4 text-sm font-medium text-accent-fg"
          >
            {t("dashboard.startOnboarding")}
          </Link>
        }
      />
    );
  }

  if (dashboard.isLoading || !dashboard.data) {
    return (
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4" aria-busy>
        {Array.from({ length: 4 }).map((_, index) => (
          <div
            key={index}
            className="h-28 animate-pulse rounded-[var(--radius-card)] bg-bg-subtle"
          />
        ))}
      </div>
    );
  }

  const data = dashboard.data;
  const next = data.funnel.next;

  return (
    <div className="space-y-5">
      {/* Section 116's top row, in its order, decided server-side so a
          redesign cannot quietly promote a diagnostic into it. */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {data.headline.map((metric) => (
          <StatTile
            key={metric.key}
            label={known(t, "metrics", metric.key, metric.label)}
            value={metricValue(metric, t)}
            hint={metric.note || undefined}
          />
        ))}
      </div>

      <div className="grid gap-5 lg:grid-cols-[1fr_20rem]">
        <div className="space-y-5">
          <Card>
            <CardHeader className="flex-row items-start justify-between gap-3">
              <CardTitle>{t("dashboard.gettingFirst")}</CardTitle>
              <span className="tabular shrink-0 text-xs text-fg-subtle">
                {/* The denominator excludes the step nobody can reach. */}
                {t("dashboard.ofMeasurable", {
                  reached: data.funnel.reached,
                  measurable: data.funnel.measurable,
                })}
              </span>
            </CardHeader>
            <CardContent className="pt-0">
              <ul>
                {data.funnel.steps.map((step) => (
                  <StepRow key={step.key} step={step} />
                ))}
              </ul>

              {next ? (
                <Link
                  href={next.path}
                  className="mt-3 flex items-start gap-2 rounded-lg border border-accent/40 bg-accent-subtle p-3 text-sm transition hover:border-accent"
                >
                  <ArrowRight
                    className="mt-0.5 size-4 shrink-0 text-accent"
                    aria-hidden
                  />
                  <span>
                    <span className="font-medium text-fg">
                      {t("dashboard.next", {
                        label: known(t, "funnel", next.key, next.label),
                      })}
                    </span>
                    <span className="block text-fg-muted">
                      {known(t, "funnelHow", next.key, next.how)}
                    </span>
                  </span>
                </Link>
              ) : (
                <p className="mt-3 text-sm text-fg-muted">{t("dashboard.allDone")}</p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{t("dashboard.bestCampaigns")}</CardTitle>
            </CardHeader>
            <CardContent className="pt-0">
              {data.best_campaigns.length === 0 ? (
                <p className="text-sm text-fg-subtle">{t("dashboard.nothingProduced")}</p>
              ) : (
                <>
                  <ul className="space-y-2">
                    {data.best_campaigns.map((row) => (
                      <li
                        key={row.campaign_id}
                        className="flex flex-wrap items-baseline justify-between gap-2 text-sm"
                      >
                        <span className="text-fg">{row.campaign_name}</span>
                        <span className="tabular text-fg-muted">
                          {row.recognised.length > 0
                            ? row.recognised
                                .map((item) =>
                                  formatMoneyMinor(item.minor, item.currency),
                                )
                                .join(" + ")
                            : t("dashboard.nothingReceived")}
                          <span className="text-fg-subtle">
                            {" "}
                            · {t("dashboard.dealCount", { count: row.deals })}
                          </span>
                        </span>
                      </li>
                    ))}
                  </ul>
                  {data.best_campaigns.some((row) => !row.accounts_for_everything) ? (
                    <p className="mt-3 flex items-start gap-1.5 text-xs text-fg-subtle">
                      <Info className="mt-0.5 size-3 shrink-0" aria-hidden />
                      {t("dashboard.untraced")}
                    </p>
                  ) : null}
                </>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{t("dashboard.needsYou")}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 pt-0">
              {data.hot_opportunities.length === 0 &&
              data.recent_conversations.length === 0 &&
              data.tasks.length === 0 ? (
                <p className="text-sm text-fg-subtle">{t("dashboard.nothingOpen")}</p>
              ) : null}

              {data.hot_opportunities.length > 0 ? (
                <div>
                  <p className="mb-1 text-xs font-medium uppercase tracking-wider text-fg-subtle">
                    {t("dashboard.openDeals")}
                  </p>
                  <ul className="space-y-1">
                    {data.hot_opportunities.map((row) => (
                      <li
                        key={row.id}
                        className="flex flex-wrap items-baseline justify-between gap-2 text-sm"
                      >
                        <span className="text-fg">
                          {row.company}
                          {row.is_qualified ? (
                            <Badge tone="accent" className="ml-1.5 text-[10px]">
                              {t("dashboard.qualified")}
                            </Badge>
                          ) : null}
                        </span>
                        <span className="tabular text-xs text-fg-muted">
                          {row.stage}
                          {row.value_minor !== null
                            ? ` · ${formatMoneyMinor(row.value_minor, row.currency)}`
                            : ` · ${t("dashboard.notSized")}`}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {data.tasks.length > 0 ? (
                <div>
                  <p className="mb-1 text-xs font-medium uppercase tracking-wider text-fg-subtle">
                    {t("dashboard.tasks")}
                  </p>
                  <ul className="space-y-1">
                    {data.tasks.map((row) => (
                      <li key={row.id} className="flex items-baseline gap-2 text-sm">
                        <Minus className="size-3 shrink-0 text-fg-subtle" aria-hidden />
                        <span
                          className={cn("text-fg", row.is_overdue && "text-negative")}
                        >
                          {row.title}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {data.recent_conversations.length > 0 ? (
                <div>
                  <p className="mb-1 text-xs font-medium uppercase tracking-wider text-fg-subtle">
                    {t("dashboard.latestReplies")}
                  </p>
                  <ul className="space-y-1">
                    {data.recent_conversations.map((row) => (
                      <li
                        key={row.id}
                        className="flex flex-wrap items-baseline justify-between gap-2 text-sm"
                      >
                        <span className="text-fg">{row.person}</span>
                        <span className="text-xs text-fg-muted">
                          {row.category
                            ? known(
                                t,
                                "replyCategory",
                                row.category,
                                row.category.replace(/_/g, " "),
                              )
                            : t("dashboard.notYetRead")}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </CardContent>
          </Card>
        </div>

        {/* "What we cannot tell you, and why" as a block, rather than
            scattered through the grid above where blanks read as zeros. */}
        <Card className="h-fit">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <EyeOff className="size-4 text-fg-subtle" aria-hidden />
              {t("dashboard.notMeasuredTitle")}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 pt-0">
            {data.unavailable.length === 0 ? (
              <p className="text-sm text-fg-subtle">{t("dashboard.everythingSourced")}</p>
            ) : (
              data.unavailable.map((metric) => (
                <div key={metric.key}>
                  <p className="text-sm text-fg">
                    {known(t, "metrics", metric.key, metric.label)}
                  </p>
                  <p className="mt-0.5 text-xs text-fg-subtle">{metric.note}</p>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
