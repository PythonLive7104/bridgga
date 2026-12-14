"use client";

import { useTranslations } from "next-intl";
import * as React from "react";

import { Badge, ScoreBadge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

/**
 * The homepage centrepiece: the whole journey from a website URL to attributed
 * revenue, shown as a stepper.
 *
 * Two deliberate choices:
 *
 * 1. Every panel is built from the same primitives the product UI uses, with
 *    seeded demo data, rather than from screenshots. Screenshots go stale the
 *    moment the app changes, cannot be translated, and are invisible to search
 *    engines and screen readers.
 * 2. The data is obviously illustrative -- fictional companies, labelled as a
 *    demo -- because PRD section 8.3 asks for evidence over AI theatre, and
 *    inventing plausible-looking customer results on a marketing page is the
 *    opposite of that.
 */

const ADVANCE_MS = 5200;

interface Step {
  id: string;
  label: string;
  caption: string;
  panel: React.ReactNode;
}

function Panel({
  title,
  hint,
  children,
}: {
  title: string;
  hint: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex h-full flex-col gap-4">
      <div>
        <h3 className="text-sm font-semibold text-fg">{title}</h3>
        <p className="mt-0.5 text-sm text-fg-muted">{hint}</p>
      </div>
      <div className="flex-1">{children}</div>
    </div>
  );
}

function Row({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <div
      className={cn(
        "flex items-center justify-between gap-3 rounded-lg border border-border bg-bg px-3 py-2.5",
        className,
      )}
    >
      {children}
    </div>
  );
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-border bg-bg px-3 py-2">
      <dt className="text-[11px] uppercase tracking-wide text-fg-subtle">{label}</dt>
      <dd className="mt-0.5 text-sm text-fg">{value}</dd>
    </div>
  );
}

type Translate = ReturnType<typeof useTranslations>;

function buildSteps(t: Translate, tp: Translate): Step[] {
  return [
    {
      id: "understand",
      label: t("s1Label"),
      caption: t("s1Caption"),
      panel: (
        <Panel title={t("s1Title")} hint={t("s1Hint")}>
          <dl className="grid gap-2 sm:grid-cols-2">
            <Field label={t("fProduct")} value={t("vProduct")} />
            <Field label={t("fModel")} value={t("vModel")} />
            <Field label={t("fSellsTo")} value={t("vSellsTo")} />
            <Field label={t("fSolves")} value={t("vSolves")} />
          </dl>
        </Panel>
      ),
    },
    {
      id: "icp",
      label: t("s2Label"),
      caption: t("s2Caption"),
      panel: (
        <Panel title={t("s2Title")} hint={t("s2Hint")}>
          <div className="space-y-2">
            <Row>
              <span className="text-sm text-fg-muted">{t("rIndustry")}</span>
              <span className="text-sm text-fg">{t("rIndustryV")}</span>
            </Row>
            <Row>
              <span className="text-sm text-fg-muted">{t("rSize")}</span>
              <span className="text-sm text-fg">{t("rSizeV")}</span>
            </Row>
            <Row>
              <span className="text-sm text-fg-muted">{t("rBuyer")}</span>
              <span className="text-sm text-fg">{t("rBuyerV")}</span>
            </Row>
            <Row>
              <span className="text-sm text-fg-muted">{t("rPain")}</span>
              <span className="flex gap-1">
                <Badge tone="accent">{t("pain1")}</Badge>
                <Badge tone="accent">{t("pain2")}</Badge>
              </span>
            </Row>
          </div>
        </Panel>
      ),
    },
    {
      id: "markets",
      label: t("s3Label"),
      caption: t("s3Caption"),
      panel: (
        <Panel title={t("s3Title")} hint={t("s3Hint")}>
          <div className="space-y-2">
            {[
              { market: "mNigeria", fit: "highFit" },
              { market: "mKenya", fit: "highFit" },
              { market: "mGhana", fit: "mediumFit" },
            ].map((row) => (
              <Row
                key={row.market}
                className="flex-col items-start sm:flex-row sm:items-center"
              >
                <div>
                  <div className="text-sm font-medium text-fg">{t(row.market)}</div>
                  <div className="text-xs text-fg-muted">{t(`${row.market}R`)}</div>
                </div>
                <Badge tone={row.fit === "highFit" ? "positive" : "warm"}>
                  {t(row.fit)}
                </Badge>
              </Row>
            ))}
          </div>
        </Panel>
      ),
    },
    {
      id: "prospects",
      label: t("s4Label"),
      caption: t("s4Caption"),
      panel: (
        <Panel title={t("s4Title")} hint={t("s4Hint")}>
          <div className="space-y-2">
            {[
              { company: "Harmattan Haulage", place: "Lagos, NG", score: 91 },
              { company: "Rift Valley Freight", place: "Nairobi, KE", score: 84 },
              { company: "Volta Distribution", place: "Tema, GH", score: 62 },
              { company: "Sahel Cold Chain", place: "Kano, NG", score: 38 },
            ].map((row) => (
              <Row key={row.company}>
                <div className="min-w-0">
                  <div className="truncate text-sm font-medium text-fg">{row.company}</div>
                  <div className="text-xs text-fg-muted">{row.place}</div>
                </div>
                <ScoreBadge score={row.score} />
              </Row>
            ))}
          </div>
        </Panel>
      ),
    },
    {
      id: "signals",
      label: t("s5Label"),
      caption: t("s5Caption"),
      panel: (
        <Panel title={t("s5Title")} hint={t("s5Hint")}>
          <div className="space-y-2">
            {[1, 2, 3].map((n) => (
              <Row
                key={n}
                className="flex-col items-start gap-1 sm:flex-row sm:items-center"
              >
                <div className="min-w-0">
                  <div className="text-sm text-fg">{t(`e${n}`)}</div>
                  <div className="text-xs text-fg-subtle">
                    {t(`e${n}s`)} &middot; {t(`e${n}a`)}
                  </div>
                </div>
                <Badge tone="hot">{t("signal")}</Badge>
              </Row>
            ))}
          </div>
        </Panel>
      ),
    },
    {
      id: "revenue",
      label: t("s6Label"),
      caption: t("s6Caption"),
      panel: (
        <Panel title={t("s6Title")} hint={t("s6Hint")}>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {[
              { label: tp("statQualified"), value: "38" },
              { label: tp("statMeetings"), value: "17" },
              { label: tp("statCustomers"), value: "6" },
              { label: tp("statPipeline"), value: tp("pipelineValue") },
            ].map((stat) => (
              <div
                key={stat.label}
                className="rounded-lg border border-border bg-bg px-3 py-3 text-center"
              >
                <div className="tabular text-xl font-semibold text-fg">{stat.value}</div>
                <div className="mt-0.5 text-xs text-fg-muted">{stat.label}</div>
              </div>
            ))}
          </div>
          <p className="mt-3 text-xs text-fg-subtle">{t("illustrative")}</p>
        </Panel>
      ),
    },
  ];
}

export function PipelineWalkthrough() {
  const t = useTranslations("walkthrough");
  const tp = useTranslations("panels");
  const STEPS = React.useMemo(() => buildSteps(t, tp), [t, tp]);
  const [active, setActive] = React.useState(0);
  const [paused, setPaused] = React.useState(false);

  React.useEffect(() => {
    if (paused) return;

    // Honour the OS setting rather than only the CSS media query: this timer
    // moves content, which a CSS transition override cannot stop.
    const reduceMotion =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduceMotion) return;

    const timer = window.setTimeout(
      () => setActive((current) => (current + 1) % STEPS.length),
      ADVANCE_MS,
    );
    return () => window.clearTimeout(timer);
  }, [active, paused, STEPS.length]);

  const activeStep = STEPS[active] ?? STEPS[0]!;

  return (
    <section
      id="how-it-works"
      aria-labelledby="walkthrough-heading"
      className="scroll-mt-16 border-t border-border bg-bg-subtle"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocusCapture={() => setPaused(true)}
    >
      <div className="mx-auto max-w-6xl px-4 py-20 sm:py-28">
        <div className="mx-auto max-w-2xl text-center">
          <Badge tone="accent">{t("eyebrow")}</Badge>
          <h2 id="walkthrough-heading" className="text-headline mt-4 text-fg">
            {t("title")}
          </h2>
          <p className="mt-4 text-fg-muted">{t("description")}</p>
        </div>

        <div className="mt-12 grid gap-6 lg:grid-cols-[18rem_1fr]">
          {/* Step list doubles as the tab list. */}
          <div
            role="tablist"
            aria-label={t("stepsLabel")}
            aria-orientation="vertical"
            className="flex gap-2 overflow-x-auto pb-2 lg:flex-col lg:overflow-visible lg:pb-0"
          >
            {STEPS.map((step, index) => {
              const selected = index === active;
              return (
                <button
                  key={step.id}
                  role="tab"
                  id={`tab-${step.id}`}
                  aria-selected={selected}
                  aria-controls={`panel-${step.id}`}
                  tabIndex={selected ? 0 : -1}
                  onClick={() => setActive(index)}
                  onKeyDown={(event) => {
                    if (event.key === "ArrowDown" || event.key === "ArrowRight") {
                      event.preventDefault();
                      setActive((current) => (current + 1) % STEPS.length);
                    }
                    if (event.key === "ArrowUp" || event.key === "ArrowLeft") {
                      event.preventDefault();
                      setActive((current) => (current - 1 + STEPS.length) % STEPS.length);
                    }
                  }}
                  className={cn(
                    "shrink-0 rounded-[var(--radius-control)] border px-3 py-3 text-left transition-colors lg:shrink",
                    selected
                      ? "border-accent/40 bg-accent-subtle"
                      : "border-border bg-surface hover:border-border-strong",
                  )}
                >
                  <span className="flex items-center gap-2">
                    <span
                      aria-hidden
                      className={cn(
                        "tabular grid size-5 shrink-0 place-items-center rounded-full text-[11px] font-semibold",
                        selected
                          ? "bg-accent text-accent-fg"
                          : "bg-bg-subtle text-fg-subtle",
                      )}
                    >
                      {index + 1}
                    </span>
                    <span
                      className={cn(
                        "whitespace-nowrap text-sm font-medium lg:whitespace-normal",
                        selected ? "text-fg" : "text-fg-muted",
                      )}
                    >
                      {step.label}
                    </span>
                  </span>
                  <span className="mt-1 hidden text-xs text-fg-subtle lg:block">
                    {step.caption}
                  </span>
                </button>
              );
            })}
          </div>

          <div
            role="tabpanel"
            id={`panel-${activeStep.id}`}
            aria-labelledby={`tab-${activeStep.id}`}
            className="min-h-[22rem] rounded-[var(--radius-card)] border border-border bg-surface p-5 shadow-[var(--shadow-card)] sm:p-6"
          >
            {activeStep.panel}
          </div>
        </div>
      </div>
    </section>
  );
}
