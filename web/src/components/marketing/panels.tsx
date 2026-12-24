import { useTranslations } from "next-intl";
import * as React from "react";

import { Badge, ScoreBadge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

/**
 * Product UI shown on the marketing page.
 *
 * Built from components, not screenshots: screenshots go stale the moment the
 * app changes, cannot be translated, and are invisible to crawlers and screen
 * readers.
 *
 * All company names here are fictional and the figures are illustrative. PRD
 * section 88 allows only verified metrics to be published as results, so
 * nothing on this page is presented as a customer outcome.
 */

/** Window chrome. Gives a flat panel the depth of a real screen. */
export function AppFrame({
  label,
  children,
  className,
}: {
  label: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "overflow-hidden rounded-[var(--radius-card)] border border-border bg-surface shadow-[var(--shadow-raised)]",
        className,
      )}
    >
      <div className="flex items-center gap-2 border-b border-border bg-bg-subtle px-4 py-2.5">
        <span aria-hidden className="flex gap-1.5">
          {["bg-signal-hot", "bg-signal-warm", "bg-positive"].map((dot) => (
            <span key={dot} className={cn("size-2.5 rounded-full opacity-60", dot)} />
          ))}
        </span>
        <span className="ml-1 truncate text-xs font-medium text-fg-subtle">{label}</span>
      </div>
      {children}
    </div>
  );
}

function Th({ children, className }: { children?: React.ReactNode; className?: string }) {
  return (
    <th
      scope="col"
      className={cn(
        "px-4 py-2.5 text-left text-[11px] font-semibold uppercase tracking-wider text-fg-subtle",
        className,
      )}
    >
      {children}
    </th>
  );
}

function Td({ children, className }: { children?: React.ReactNode; className?: string }) {
  return <td className={cn("px-4 py-3 align-middle text-sm", className)}>{children}</td>;
}

const PROSPECT_ROWS = [
  { n: 1, score: 91, signals: 3, status: "ready" },
  { n: 2, score: 84, signals: 2, status: "ready" },
  { n: 3, score: 62, signals: 1, status: "review" },
  { n: 4, score: 38, signals: 0, status: "lowFit" },
] as const;

/** The prospect table from PRD section 117. */
export function ProspectTablePanel() {
  const t = useTranslations("panels");
  return (
    <AppFrame label={t("prospectsFrame")}>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse">
          <thead className="border-b border-border bg-bg">
            <tr>
              <Th>{t("company")}</Th>
              <Th className="hidden sm:table-cell">{t("buyer")}</Th>
              <Th className="hidden md:table-cell">{t("location")}</Th>
              <Th className="hidden lg:table-cell">{t("industry")}</Th>
              <Th>{t("score")}</Th>
              <Th className="hidden sm:table-cell">{t("signals")}</Th>
              <Th>{t("status")}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {PROSPECT_ROWS.map((row) => (
              <tr key={row.n} className="transition-colors hover:bg-bg-subtle">
                <Td className="font-medium text-fg">{t(`c${row.n}`)}</Td>
                <Td className="hidden text-fg-muted sm:table-cell">{t(`k${row.n}`)}</Td>
                <Td className="hidden text-fg-muted md:table-cell">{t(`p${row.n}`)}</Td>
                <Td className="hidden text-fg-muted lg:table-cell">{t(`i${row.n}`)}</Td>
                <Td>
                  <ScoreBadge score={row.score} />
                </Td>
                <Td className="tabular hidden text-fg-muted sm:table-cell">
                  {row.signals}
                </Td>
                <Td>
                  <Badge
                    tone={
                      row.status === "ready"
                        ? "positive"
                        : row.status === "review"
                          ? "warm"
                          : "neutral"
                    }
                  >
                    {t(row.status)}
                  </Badge>
                </Td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="border-t border-border px-4 py-2.5 text-xs text-fg-subtle">
        {t("tableNote")}
      </p>
    </AppFrame>
  );
}

const SIGNAL_ROWS = [
  { n: 1, confidence: 92, tone: "hot" as const },
  { n: 2, confidence: 88, tone: "hot" as const },
  { n: 3, confidence: 74, tone: "warm" as const },
  { n: 4, confidence: 61, tone: "cold" as const },
];

/** Signals always carry source, time and confidence (PRD section 33). */
export function SignalEvidencePanel() {
  const t = useTranslations("panels");
  return (
    <AppFrame label={t("signalsFrame")}>
      <ul className="divide-y divide-border">
        {SIGNAL_ROWS.map((signal) => (
          <li key={signal.n} className="flex items-start gap-3 px-4 py-3.5">
            <span
              aria-hidden
              className={cn(
                "mt-1.5 size-2 shrink-0 rounded-full",
                signal.tone === "hot"
                  ? "bg-signal-hot"
                  : signal.tone === "warm"
                    ? "bg-signal-warm"
                    : "bg-signal-cold",
              )}
            />
            <div className="min-w-0 flex-1">
              <p className="text-sm text-fg">{t(`sig${signal.n}`)}</p>
              <p className="mt-0.5 text-xs text-fg-subtle">
                {t(`src${signal.n}`)} &middot; {t(`age${signal.n}`)}
              </p>
            </div>
            <Badge tone={signal.tone} className="tabular shrink-0">
              {signal.confidence}%
            </Badge>
          </li>
        ))}
      </ul>
      <p className="border-t border-border px-4 py-2.5 text-xs text-fg-subtle">
        {t("signalsNote")}
      </p>
    </AppFrame>
  );
}

/** The explainability format from PRD section 119. */
export function WhyContactPanel() {
  const t = useTranslations("panels");
  return (
    <AppFrame label={t("whyFrame")}>
      <div className="space-y-4 p-5">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone="hot">{t("highOpportunity")}</Badge>
          <span className="tabular text-xs text-fg-subtle">{t("confidence")}</span>
        </div>

        <p className="text-sm text-fg">{t("whyText")}</p>

        <div>
          <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-fg-subtle">
            {t("evidenceHeading")}
          </p>
          <ul className="space-y-1.5">
            {["ev1", "ev2", "ev3", "ev4"].map((key) => (
              <li key={key} className="flex gap-2 text-sm text-fg-muted">
                <span
                  aria-hidden
                  className="mt-2 size-1 shrink-0 rounded-full bg-accent"
                />
                {t(key)}
              </li>
            ))}
          </ul>
        </div>

        <p className="rounded-lg border border-border bg-bg px-3 py-2 text-xs text-fg-subtle">
          {t("whyNote")}
        </p>
      </div>
    </AppFrame>
  );
}

/** Generic versus researched outreach, side by side. */
export function OutreachComparePanel() {
  const t = useTranslations("panels");
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <AppFrame label={t("genericFrame")} className="shadow-[var(--shadow-card)]">
        <div className="space-y-2 p-5">
          <Badge tone="negative">{t("massSend")}</Badge>
          <p className="text-sm text-fg-muted">
            {t("genericText", { firstName: "{{first_name}}", company: "{{company}}" })}
          </p>
          <p className="pt-1 text-xs text-fg-subtle">{t("genericNote")}</p>
        </div>
      </AppFrame>

      <AppFrame label={t("researchedFrame")}>
        <div className="space-y-2 p-5">
          <Badge tone="positive">{t("evidenceBacked")}</Badge>
          <p className="text-sm text-fg">{t("researchedText")}</p>
          <p className="pt-1 text-xs text-fg-subtle">{t("researchedNote")}</p>
        </div>
      </AppFrame>
    </div>
  );
}

const AGENT_MODES = ["Manual", "Copilot", "Autopilot"] as const;

/** The three agent modes from PRD section 41, with Autopilot's gating stated. */
export function AgentModesPanel() {
  const t = useTranslations("panels");
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      {AGENT_MODES.map((mode, index) => (
        <div
          key={mode}
          className={cn(
            "flex flex-col gap-2 rounded-[var(--radius-card)] border bg-surface p-5",
            index === 1
              ? "border-accent/40 shadow-[var(--shadow-card)]"
              : "border-border",
          )}
        >
          <div className="flex items-center gap-2">
            <h3 className="text-sm font-semibold text-fg">{t(`mode${mode}`)}</h3>
            {index === 1 ? <Badge tone="accent">{t("default")}</Badge> : null}
            {index === 2 ? <Badge>{t("planned")}</Badge> : null}
          </div>
          <p className="text-sm text-fg">{t(`mode${mode}Summary`)}</p>
          <p className="text-xs text-fg-subtle">{t(`mode${mode}Detail`)}</p>
        </div>
      ))}
    </div>
  );
}

const PIPELINE = [
  { stage: "stageEngaged", count: 24 },
  { stage: "stageQualified", count: 11 },
  { stage: "stageMeeting", count: 6 },
  { stage: "stageWon", count: 2 },
] as const;

export function PipelineBoardPanel() {
  const t = useTranslations("panels");
  return (
    <AppFrame label={t("pipelineFrame")}>
      <div className="grid grid-cols-2 gap-px bg-border lg:grid-cols-4">
        {PIPELINE.map((column) => (
          <div key={column.stage} className="bg-surface p-3">
            <div className="mb-2 flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wide text-fg-subtle">
                {t(column.stage)}
              </span>
              <span className="tabular text-xs text-fg-muted">{column.count}</span>
            </div>
            <div className="space-y-1.5">
              {Array.from({ length: Math.min(3, column.count) }).map((_, index) => (
                <div
                  key={index}
                  className="rounded-md border border-border bg-bg px-2 py-2"
                  aria-hidden
                >
                  <div className="h-1.5 w-2/3 rounded-full bg-border-strong" />
                  <div className="mt-1.5 h-1.5 w-1/3 rounded-full bg-border" />
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </AppFrame>
  );
}

const CAMPAIGN_ROWS = [
  { n: 1, won: 4, roi: "6.1x" },
  { n: 2, won: 2, roi: "3.4x" },
  { n: 3, won: 0, roi: "0.0x" },
] as const;

/** Revenue attribution — the differentiator, so it gets the most weight. */
export function RevenuePanel() {
  const t = useTranslations("panels");
  const stats = [
    { label: t("statQualified"), value: "38" },
    { label: t("statMeetings"), value: "17" },
    { label: t("statCustomers"), value: "6" },
    { label: t("statPipeline"), value: t("pipelineValue") },
  ];
  return (
    <AppFrame label={t("revenueFrame")}>
      <div className="divide-y divide-border">
        <div className="grid grid-cols-2 gap-px bg-border sm:grid-cols-4">
          {stats.map((stat) => (
            <div key={stat.label} className="bg-surface px-4 py-5 text-center">
              <div className="tabular text-2xl font-semibold text-fg">{stat.value}</div>
              <div className="mt-0.5 text-xs text-fg-muted">{stat.label}</div>
            </div>
          ))}
        </div>

        <div className="space-y-2 p-4">
          {CAMPAIGN_ROWS.map((row) => (
            <div
              key={row.n}
              className="flex items-center justify-between gap-3 rounded-lg border border-border bg-bg px-3 py-2.5"
            >
              <span className="min-w-0 truncate text-sm text-fg">
                {t(`camp${row.n}`)}
              </span>
              <span className="flex shrink-0 items-center gap-2">
                <span className="tabular text-xs text-fg-muted">
                  {t("won", { count: row.won })}
                </span>
                <Badge tone={row.won > 0 ? "positive" : "neutral"} className="tabular">
                  {row.roi}
                </Badge>
              </span>
            </div>
          ))}
        </div>
      </div>
      <p className="border-t border-border px-4 py-2.5 text-xs text-fg-subtle">
        {t("revenueNote")}
      </p>
    </AppFrame>
  );
}
