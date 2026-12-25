"use client";

import { AlertTriangle, Ban, Check, Clock, Eye, Pause, Send, Square } from "lucide-react";
import { useTranslations } from "next-intl";
import { useParams } from "next/navigation";
import * as React from "react";

import { CampaignMessages } from "@/components/layout/campaign-messages";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError } from "@/lib/api/client";
import type { AnalyticsTile, PreLaunchNote, PreLaunchPanel } from "@/lib/api/types";
import { useCampaignAnalytics } from "@/lib/hooks/use-analytics";
import {
  useCampaign,
  useLaunchCampaign,
  usePauseCampaign,
  usePreLaunch,
  useStopCampaign,
} from "@/lib/hooks/use-campaigns";
import { cn, formatMoneyMinor } from "@/lib/utils";

/**
 * The last screen before anything is sent (PRD sections 36 and 8.4).
 *
 * **The launch button is disabled by the server's answer, not this page's.**
 * `can_launch` comes from the same checks the launch endpoint runs, so the
 * button and the action cannot disagree -- and a blocking note has no
 * override, because the way past it is to change the fact it describes. A
 * panel that says "you may not email these 41 people" beside a working button
 * is a panel nobody reads twice.
 *
 * **Blocking and warning look different and read differently.** A block is a
 * refusal with a fix. A warning is "this will go worse than you expect",
 * which is the customer's call. Collapsing them into one yellow list teaches
 * people to scroll past all of it.
 *
 * **Samples cost money, so they are fetched once, on request.** Each one is a
 * model call. A panel that refreshed them on window focus would bill somebody
 * for alt-tabbing.
 *
 * **The message count is labelled as an upper bound.** `stop_on_reply` means
 * the real number is lower, and quoting the lower one would understate what
 * is being approved.
 */

type Translate = ReturnType<typeof useTranslations>;

function money(microUsd: number, t: Translate): string {
  if (microUsd <= 0) return t("nothing");
  const dollars = microUsd / 1_000_000;
  if (dollars < 0.01) return t("underCent");
  return t("about", { amount: dollars.toFixed(2) });
}

function Note({ note }: { note: PreLaunchNote }) {
  const blocking = note.severity === "blocking";
  const Icon = blocking ? Ban : AlertTriangle;
  return (
    <li
      className={cn(
        "flex gap-3 rounded-lg border p-3",
        blocking ? "border-negative/40 bg-negative/8" : "border-border bg-bg-subtle",
      )}
    >
      <Icon
        className={cn(
          "mt-0.5 size-4 shrink-0",
          blocking ? "text-negative" : "text-signal-warm",
        )}
        aria-hidden
      />
      <div className="min-w-0">
        <p className="text-sm text-fg">{note.message}</p>
        {note.fix ? <p className="mt-1 text-sm text-fg-subtle">{note.fix}</p> : null}
      </div>
    </li>
  );
}

function Numbers({ panel }: { panel: PreLaunchPanel }) {
  const t = useTranslations("campaignDetail");
  const rows: Array<[string, string]> = [
    [t("audience"), t("audienceValue", { count: panel.active })],
    [t("sequence"), t("sequenceValue", { count: panel.steps })],
    [t("atMost"), t("atMostValue", { count: panel.max_messages.toLocaleString() })],
    [t("capacity"), t("capacityValue", { count: panel.daily_capacity.toLocaleString() })],
    [
      t("timeToReach"),
      panel.days_to_first_pass
        ? t("days", { count: panel.days_to_first_pass })
        : t("notKnown"),
    ],
    [
      t("aiCost"),
      panel.personalized_steps === 0
        ? t("asWritten")
        : money(panel.estimated_ai_cost_micro_usd, t),
    ],
  ];

  return (
    <dl className="divide-y divide-border">
      {rows.map(([label, value]) => (
        <div key={label} className="flex justify-between gap-4 py-2.5">
          <dt className="text-sm text-fg-subtle">{label}</dt>
          <dd className="text-right text-sm font-medium text-fg">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * Section 118's figures for one campaign.
 *
 * The server sends `headline` before `diagnostics` and this renders them in
 * that order, which is the whole mechanism: section 118 requires qualified
 * opportunities and revenue to take visual priority, and section 8.8 says
 * the biggest number on a screen is the one a team chases. Audience,
 * messages sent and delivery are all here — below, smaller, where they
 * serve as diagnostics rather than targets.
 */
function CampaignAnalytics({ id }: { id: string }) {
  const t = useTranslations("campaignDetail");
  const tm = useTranslations("metrics");
  const label = (tile: AnalyticsTile) => (tm.has(tile.key) ? tm(tile.key) : tile.label);
  const analytics = useCampaignAnalytics(id);
  const data = analytics.data;

  if (analytics.isLoading) {
    return <div className="h-24 animate-pulse rounded bg-bg-subtle" aria-busy />;
  }
  if (!data) return null;

  const show = (tile: AnalyticsTile) => {
    if (tile.state === "unavailable") return t("notMeasured");
    if (tile.amounts.length > 0) {
      return tile.amounts
        .map((item) => formatMoneyMinor(item.minor, item.currency))
        .join(" + ");
    }
    return tile.value === null ? t("notMeasured") : String(tile.value);
  };

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-5">
        {data.headline.map((tile) => (
          <div key={tile.key} className="rounded-lg border border-border p-3">
            <p className="text-xs font-medium tracking-wider text-fg-subtle uppercase">
              {label(tile)}
            </p>
            <p className="tabular mt-1 text-2xl font-semibold text-fg">{show(tile)}</p>
          </div>
        ))}
      </div>

      <div>
        <p className="mb-2 text-xs font-medium tracking-wider text-fg-subtle uppercase">
          {t("diagnostics")}
        </p>
        <dl className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
          {data.diagnostics.map((tile) => (
            <div key={tile.key} className="flex items-baseline gap-1.5">
              <dt className="text-fg-subtle">{label(tile)}</dt>
              <dd className="tabular text-fg-muted" title={tile.note || undefined}>
                {show(tile)}
              </dd>
            </div>
          ))}
        </dl>
      </div>

      {/* Shown, not dropped. A missing figure would make the panel look
          complete; each one says why it has no source. */}
      {data.unavailable.length > 0 ? (
        <div className="space-y-1 border-t border-border pt-3">
          {data.unavailable.map((tile) => (
            <p key={tile.key} className="text-xs text-fg-subtle">
              <span className="text-fg-muted">{label(tile)}:</span> {tile.note}
            </p>
          ))}
        </div>
      ) : null}
    </div>
  );
}

export default function CampaignDetailPage() {
  const t = useTranslations("campaignDetail");
  const ts = useTranslations("campaignStatus");
  const params = useParams<{ id: string }>();
  const id = params?.id;

  const [wantSamples, setWantSamples] = React.useState(false);
  const [error, setError] = React.useState<string>("");

  const campaign = useCampaign(id);
  const panel = usePreLaunch(id, wantSamples);
  const launch = useLaunchCampaign(id);
  const pause = usePauseCampaign(id);
  const stop = useStopCampaign(id);

  const data = panel.data;
  const blocking = data?.notes.filter((n) => n.severity === "blocking") ?? [];
  const warnings = data?.notes.filter((n) => n.severity === "warning") ?? [];

  async function run(action: typeof launch, reason?: string) {
    setError("");
    try {
      await action.mutateAsync(reason);
      void panel.refetch();
    } catch (exc) {
      setError(
        exc instanceof ApiError
          ? exc.fieldErrors.detail?.[0] || exc.message
          : t("somethingWrong"),
      );
    }
  }

  if (campaign.isLoading) {
    return (
      <div className="mx-auto w-full max-w-3xl px-4 py-8" aria-busy>
        <div className="h-8 w-56 animate-pulse rounded bg-bg-subtle" />
        <div className="mt-6 h-64 animate-pulse rounded-xl bg-bg-subtle" />
      </div>
    );
  }

  if (campaign.isError || !campaign.data) {
    return (
      <div className="mx-auto w-full max-w-3xl px-4 py-8">
        <p className="text-sm text-negative">{t("loadFailed")}</p>
      </div>
    );
  }

  const record = campaign.data;
  const running = record.status === "running" || record.status === "scheduled";
  const finished = record.status === "completed" || record.status === "stopped";

  return (
    <div className="mx-auto w-full max-w-3xl px-4 py-8">
      <header className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="truncate text-2xl font-semibold tracking-tight text-fg">
            {record.name}
          </h1>
          <p className="mt-1 text-sm text-fg-subtle">
            {record.launched_at
              ? t("launchedBy", { who: record.launched_by_email ?? t("teammate") })
              : t("notLaunched")}
            {record.stop_reason ? ` · ${record.stop_reason}` : ""}
          </p>
        </div>
        <Badge tone={record.status === "running" ? "hot" : "neutral"}>
          {ts.has(record.status) ? ts(record.status) : record.status}
        </Badge>
      </header>

      <Card>
        <CardHeader>
          <CardTitle>{t("before")}</CardTitle>
        </CardHeader>
        <CardContent className="pt-0">
          {panel.isLoading ? (
            <div className="h-40 animate-pulse rounded bg-bg-subtle" aria-busy />
          ) : data ? (
            <>
              <Numbers panel={data} />

              {blocking.length > 0 ? (
                <section className="mt-5">
                  <h4 className="mb-2 text-sm font-semibold text-negative">
                    {blocking.length === 1
                      ? t("fixOne")
                      : t("fixMany", { count: blocking.length })}
                  </h4>
                  <ul className="space-y-2">
                    {blocking.map((note, index) => (
                      <Note key={`${note.code}-${index}`} note={note} />
                    ))}
                  </ul>
                </section>
              ) : null}

              {warnings.length > 0 ? (
                <section className="mt-5">
                  <h4 className="mb-2 text-sm font-semibold text-fg-muted">
                    {t("worth")}
                  </h4>
                  <ul className="space-y-2">
                    {warnings.map((note, index) => (
                      <Note key={`${note.code}-${index}`} note={note} />
                    ))}
                  </ul>
                </section>
              ) : null}

              {blocking.length === 0 && warnings.length === 0 ? (
                <p className="mt-5 flex items-center gap-2 text-sm text-fg-subtle">
                  <Check className="size-4 text-positive" aria-hidden />
                  {t("clear")}
                </p>
              ) : null}
            </>
          ) : (
            <p className="text-sm text-negative">{t("checksFailed")}</p>
          )}
        </CardContent>
      </Card>

      <CampaignMessages campaign={record} />

      <Card className="mt-4">
        <CardHeader>
          <CardTitle>{t("samples")}</CardTitle>
        </CardHeader>
        <CardContent className="pt-0">
          {!wantSamples ? (
            <div>
              <p className="text-sm text-fg-subtle">{t("samplesBody")}</p>
              <Button
                variant="secondary"
                className="mt-3"
                onClick={() => setWantSamples(true)}
              >
                <Eye className="size-4" aria-hidden />
                {t("writeSamples")}
              </Button>
            </div>
          ) : panel.isFetching ? (
            <div className="h-28 animate-pulse rounded bg-bg-subtle" aria-busy />
          ) : data && data.samples.length > 0 ? (
            <ul className="space-y-4">
              {data.samples.map((sample) => (
                <li
                  key={sample.to}
                  className="rounded-lg border border-border bg-bg-subtle p-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-xs text-fg-subtle">{t("to", { to: sample.to })}</p>
                    {sample.variant ? (
                      <Badge tone="neutral">{sample.variant}</Badge>
                    ) : null}
                  </div>
                  <p className="mt-2 text-sm font-medium text-fg">{sample.subject}</p>
                  <p className="mt-1 whitespace-pre-wrap text-sm text-fg-muted">
                    {sample.body}
                  </p>
                  {!sample.personalized && sample.note ? (
                    // The honest half of personalisation: which messages the
                    // agent declined to improve, and why.
                    <p className="mt-2 text-xs text-fg-subtle">{sample.note}</p>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-fg-subtle">{t("noEnrolled")}</p>
          )}
        </CardContent>
      </Card>

      {(running || finished) && id ? (
        <Card className="mt-5">
          <CardHeader>
            <CardTitle>{t("doing")}</CardTitle>
          </CardHeader>
          <CardContent className="pt-0">
            <CampaignAnalytics id={id} />
          </CardContent>
        </Card>
      ) : null}

      {error ? (
        <p className="mt-4 rounded-lg border border-negative/40 bg-negative/8 p-3 text-sm text-negative">
          {error}
        </p>
      ) : null}

      <div className="mt-6 flex flex-wrap gap-3">
        {!running && !finished ? (
          <Button
            onClick={() => void run(launch)}
            loading={launch.isPending}
            disabled={!data?.can_launch || launch.isPending}
          >
            <Send className="size-4" aria-hidden />
            {t("launch")}
          </Button>
        ) : null}

        {running ? (
          <Button
            variant="secondary"
            onClick={() => void run(pause, "Paused from the campaign page.")}
            loading={pause.isPending}
          >
            <Pause className="size-4" aria-hidden />
            {t("pause")}
          </Button>
        ) : null}

        {!finished ? (
          <Button
            variant="ghost"
            onClick={() => void run(stop, "Stopped from the campaign page.")}
            loading={stop.isPending}
          >
            <Square className="size-4" aria-hidden />
            {t("stop")}
          </Button>
        ) : null}
      </div>

      {!running && !finished && data && !data.can_launch ? (
        <p className="mt-3 flex items-start gap-2 text-sm text-fg-subtle">
          <Clock className="mt-0.5 size-4 shrink-0" aria-hidden />
          {t("blockedHint")}
        </p>
      ) : null}
    </div>
  );
}
