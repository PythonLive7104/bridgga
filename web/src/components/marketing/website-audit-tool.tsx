"use client";

import { AlertTriangle, ArrowRight, Check, Loader2, Search, X } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiFetch, ApiError } from "@/lib/api/client";
import type { WebsiteAudit, WebsiteAuditCheck } from "@/lib/api/types";
import { cn, scoreBand } from "@/lib/utils";

/**
 * The free website sales audit (PRD sections 17 and 49).
 *
 * **The result is shown in full, immediately, to anybody.** Section 17 asks
 * for a useful free result and an *optional* signup, in that order. Gating
 * the findings behind an email turns the tool into an ad with a text field,
 * and the people worth reaching are exactly the ones who will not pay that
 * price to a product they have not seen work.
 *
 * **Failures lead, not the score.** A number at the top is a vanity metric; a
 * reader came to find out what to change. The failed checks are listed first,
 * heaviest first, each with its fix, and the passing ones are available
 * underneath for anyone who wants to see what was looked at.
 *
 * **Measured and judged are labelled.** Five of the eight dimensions are
 * counted from the HTML and three are a model's opinion. A reader who knows
 * their own site will test the first thing they can check, so the distinction
 * is on the page rather than in a footnote.
 */

const DIMENSION_KEYS: Record<string, string> = {
  value_proposition: "dimValue",
  icp_clarity: "dimIcp",
  conversion: "dimConversion",
  cta: "dimCta",
  trust: "dimTrust",
  pricing_clarity: "dimPricing",
  seo: "dimSeo",
  aeo: "dimAeo",
};

type Translate = ReturnType<typeof useTranslations>;

function dimensionLabel(t: Translate, dimension: string): string {
  const key = DIMENSION_KEYS[dimension];
  return key ? t(key) : dimension;
}

const JUDGED = new Set(["value_proposition", "icp_clarity", "conversion"]);

function ScoreRing({ score, band }: { score: number; band: string }) {
  const t = useTranslations("audit");
  return (
    <div className="flex items-baseline gap-2">
      <span className="tabular text-5xl font-semibold tracking-tight text-fg">
        {score}
      </span>
      <span className="text-sm text-fg-subtle">{t("outOf")}</span>
      <Badge tone={scoreBand(score)} className="ml-2 capitalize">
        {{ high: t("bandHigh"), medium: t("bandMedium"), low: t("bandLow") }[band] ?? band}
      </Badge>
    </div>
  );
}

function DimensionRow({
  dimension,
  score,
  note,
}: {
  dimension: string;
  score: number;
  note?: string;
}) {
  const t = useTranslations("audit");
  return (
    <li className="space-y-1 py-2">
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-sm text-fg">
          {dimensionLabel(t, dimension)}
          <span className="ml-2 text-xs text-fg-subtle">
            {JUDGED.has(dimension) ? t("judged") : t("measured")}
          </span>
        </span>
        <span className="tabular text-sm text-fg-muted">{score}</span>
      </div>
      <div className="h-1 overflow-hidden rounded-full bg-bg-subtle">
        <div
          className={cn(
            "h-full rounded-full",
            score >= 75
              ? "bg-signal-hot"
              : score >= 45
                ? "bg-signal-warm"
                : "bg-signal-cold",
          )}
          style={{ width: `${score}%` }}
        />
      </div>
      {note ? <p className="text-xs text-fg-subtle">{note}</p> : null}
    </li>
  );
}

function CheckRow({ check }: { check: WebsiteAuditCheck }) {
  const t = useTranslations("audit");
  return (
    <li className="flex gap-2 py-2">
      {check.passed ? (
        <Check aria-hidden className="mt-0.5 size-4 shrink-0 text-positive" />
      ) : (
        <X aria-hidden className="mt-0.5 size-4 shrink-0 text-negative" />
      )}
      <div className="min-w-0">
        <p className="text-sm text-fg">{check.detail}</p>
        {check.fix ? <p className="text-xs text-fg-muted">{check.fix}</p> : null}
      </div>
      <span className="ml-auto shrink-0 text-xs text-fg-subtle">
        {dimensionLabel(t, check.dimension)}
      </span>
    </li>
  );
}

function Result({ audit }: { audit: WebsiteAudit }) {
  const t = useTranslations("audit");
  const [showPassing, setShowPassing] = React.useState(false);
  const passing = audit.checks.filter((check) => check.passed);

  return (
    <div className="space-y-6">
      <Card>
        <CardContent className="space-y-4 p-5">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="text-xs uppercase tracking-wide text-fg-subtle">
                {audit.domain || audit.url}
              </p>
              <ScoreRing score={audit.overall_score} band={audit.band} />
            </div>
            {audit.what_they_sell ? (
              <div className="max-w-sm text-sm text-fg-muted">
                <p>
                  <span className="text-fg-subtle">{t("readsAs")}</span>
                  {audit.what_they_sell}
                </p>
                <p>
                  <span className="text-fg-subtle">{t("forWho")}</span>
                  {audit.who_its_for || (
                    <span className="text-signal-warm">
                      {t("noAudience")}
                    </span>
                  )}
                </p>
              </div>
            ) : null}
          </div>

          {!audit.judged ? (
            // Said plainly rather than hidden. A reader is entitled to know
            // that three of the eight dimensions are missing from this run.
            <p className="flex items-start gap-1.5 text-xs text-signal-warm">
              <AlertTriangle aria-hidden className="mt-0.5 size-3 shrink-0" />
              {t("noJudgement")}
            </p>
          ) : null}

          <ul className="divide-y divide-border/60">
            {Object.entries(audit.scores).map(([dimension, score]) => (
              <DimensionRow
                key={dimension}
                dimension={dimension}
                score={score}
                note={audit.notes[dimension]}
              />
            ))}
          </ul>
        </CardContent>
      </Card>

      {audit.failed_checks.length ? (
        <section>
          <h2 className="text-sm font-semibold text-fg">
            {t("toFix", { count: audit.failed_checks.length })}
          </h2>
          <p className="mt-1 text-sm text-fg-muted">
            {t("heaviest")}
          </p>
          <Card className="mt-3">
            <CardContent className="p-4">
              <ul className="divide-y divide-border/60">
                {audit.failed_checks.map((check) => (
                  <CheckRow key={check.id} check={check} />
                ))}
              </ul>
            </CardContent>
          </Card>
        </section>
      ) : (
        <p className="text-sm text-fg-muted">
          {t("allPassed")}
        </p>
      )}

      {audit.recommendations.length ? (
        <section>
          <h2 className="text-sm font-semibold text-fg">{t("whatToDo")}</h2>
          <ul className="mt-3 space-y-3">
            {audit.recommendations.map((item, index) => (
              <li key={index}>
                <Card>
                  <CardContent className="p-4">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="text-sm font-medium text-fg">{item.title}</p>
                      {/* Impact and effort together are what make a list of
                          suggestions an order of work. */}
                      <Badge tone={item.impact === "high" ? "accent" : "neutral"}>
                        {t("impact", { level: levelLabel(t, item.impact) })}
                      </Badge>
                      <Badge tone="neutral">{t("effort", { level: levelLabel(t, item.effort) })}</Badge>
                    </div>
                    {item.detail ? (
                      <p className="mt-1 text-sm text-fg-muted">{item.detail}</p>
                    ) : null}
                  </CardContent>
                </Card>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section>
        <h2 className="text-sm font-semibold text-fg">{t("performance")}</h2>
        <p className="mt-1 text-sm text-fg-muted">
          {t("performanceNote")}
        </p>
        <Card className="mt-3">
          <CardContent className="p-4">
            <dl className="grid gap-3 sm:grid-cols-2">
              {audit.performance.map((item) => (
                <div key={item.label}>
                  <dt className="text-xs uppercase tracking-wide text-fg-subtle">
                    {item.label}
                  </dt>
                  <dd className="text-sm text-fg">{item.value}</dd>
                  {item.note ? (
                    <dd className="text-xs text-signal-warm">{item.note}</dd>
                  ) : null}
                </div>
              ))}
            </dl>
          </CardContent>
        </Card>
      </section>

      {showPassing ? (
        <Card>
          <CardContent className="p-4">
            <ul className="divide-y divide-border/60">
              {passing.map((check) => (
                <CheckRow key={check.id} check={check} />
              ))}
            </ul>
          </CardContent>
        </Card>
      ) : (
        <Button variant="ghost" size="sm" onClick={() => setShowPassing(true)}>
          {t("showPassing", { count: passing.length })}
        </Button>
      )}

      <Card className="gradient-wash">
        <CardContent className="flex flex-wrap items-center justify-between gap-4 p-5">
          <div>
            <p className="text-sm font-medium text-fg">
              {t("ctaTitle")}
            </p>
            <p className="text-sm text-fg-muted">
              {t("ctaBody")}
            </p>
          </div>
          <Link
            href="/auth/signup"
            className="inline-flex h-11 items-center justify-center gap-2 rounded-[var(--radius-control)] bg-accent px-6 text-sm font-medium text-accent-fg transition-colors hover:bg-accent-hover"
          >
            {t("ctaButton")}
            <ArrowRight aria-hidden className="size-4" />
          </Link>
        </CardContent>
      </Card>
    </div>
  );
}

/** The server sends "high", "medium" and "low" as words; show them in the page's language. */
function levelLabel(t: Translate, level: string): string {
  const key = { high: "levelHigh", medium: "levelMedium", low: "levelLow" }[level];
  return key ? t(key) : level;
}

export function WebsiteAuditTool() {
  const t = useTranslations("audit");
  const [url, setUrl] = React.useState("");
  const [audit, setAudit] = React.useState<WebsiteAudit | null>(null);
  const [running, setRunning] = React.useState(false);
  const [error, setError] = React.useState("");

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!url.trim() || running) return;

    setRunning(true);
    setError("");
    try {
      const result = await apiFetch<WebsiteAudit>("/api/v1/tools/website-audit", {
        method: "POST",
        body: { url: url.trim() },
      });
      setAudit(result);
      if (result.status !== "ready") {
        setError(result.error_reason || t("unreadable"));
      }
    } catch (caught) {
      // A throttle is the likely failure here, and "too many requests" is a
      // sentence, not a status code.
      setError(
        caught instanceof ApiError && caught.status === 429
          ? t("tooMany")
          : t("failed"),
      );
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="mx-auto max-w-4xl px-4 py-16 sm:py-24">
      <h1 className="text-3xl font-semibold tracking-tight text-fg sm:text-4xl">
        {t("heading")}
      </h1>
      <p className="mt-3 max-w-2xl text-fg-muted">
        {t("intro")}
      </p>

      <form onSubmit={submit} className="mt-6 flex flex-wrap items-end gap-3">
        <Input
          label={t("website")}
          type="text"
          inputMode="url"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
          placeholder={t("placeholder")}
          className="min-w-64 flex-1"
          autoComplete="url"
        />
        <Button type="submit" loading={running} disabled={!url.trim()}>
          {running ? (
            <Loader2 aria-hidden className="size-4 animate-spin" />
          ) : (
            <Search aria-hidden className="size-4" />
          )}
          {t("run")}
        </Button>
      </form>

      {error ? (
        <p role="alert" className="mt-3 text-sm text-negative">
          {error}
        </p>
      ) : null}

      {audit && audit.status === "ready" ? (
        <div className="mt-10">
          <Result audit={audit} />
        </div>
      ) : null}
    </div>
  );
}
