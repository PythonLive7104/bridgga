"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useAdvisorReport, useAskAdvisor } from "@/lib/hooks/use-advisor";

const AREA_WORDS: Record<string, string> = {
  icp: "Who you sell to",
  targeting: "Audience",
  signals: "Timing",
  deliverability: "Getting delivered",
  messaging: "The message",
  replies: "Replies",
  qualification: "Following up",
  meetings: "Meetings",
  closing: "Closing",
  website: "Your website",
  pricing: "Pricing",
  "your market": "Your market",
};

const SEVERITY_WORDS: Record<string, string> = {
  high: "Fix first",
  medium: "Worth fixing",
  low: "Worth a look",
  info: "Worth knowing",
};

export default function AdvisorPage() {
  const { data, isLoading } = useAdvisorReport();
  const ask = useAskAdvisor();
  const report = ask.data?.report ?? data?.report ?? null;

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <header>
        <h1 className="text-xl font-semibold text-fg">AI Advisor</h1>
        <p className="text-sm text-fg-muted">
          Why aren&apos;t you getting customers? This reads your own numbers, finds the earliest
          step that is going wrong, and says what to try.
        </p>
      </header>

      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => ask.mutate(false)} disabled={ask.isPending || isLoading}>
          {ask.isPending ? "Looking at your numbers…" : "Why aren't I getting customers?"}
        </Button>
        {report ? (
          <>
            <Button variant="ghost" size="sm" onClick={() => ask.mutate(true)} disabled={ask.isPending}>
              Re-run
            </Button>
            <span className="text-xs text-fg-muted">
              {report.saved_copy ? "Saved report from " : "Made "}
              {new Date(report.created_at).toLocaleString()}
              {report.saved_copy ? " (nothing has changed since)" : ""}
            </span>
          </>
        ) : null}
      </div>
      {ask.isError ? <p className="text-sm text-negative">{ask.error.message}</p> : null}

      {report ? (
        <>
          <Card className="space-y-2 p-4">
            <h2 className="font-medium text-fg">
              {report.mode === "setup" ? "Where setup stands" : "The diagnosis"}
            </h2>
            <p className="text-sm text-fg">{report.summary}</p>
            <p className="text-xs text-fg-muted">
              {report.ai_used
                ? "Worded with AI. The findings below are counted from your data, not written by it."
                : "The findings below are counted from your data. No AI wrote them."}
              {report.ai_note ? ` ${report.ai_note}` : ""}
            </p>
          </Card>

          {report.recommendations.length > 0 ? (
            <section className="space-y-3">
              <h2 className="font-medium text-fg">What to do, in order</h2>
              {report.recommendations.map((r, i) => (
                <Card key={r.finding_id} className="space-y-2 p-4">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-semibold text-fg-muted">{i + 1}.</span>
                    <Badge>{SEVERITY_WORDS[r.severity] ?? r.severity}</Badge>
                    <span className="text-xs text-fg-muted">{AREA_WORDS[r.area] ?? r.area}</span>
                  </div>
                  <p className="text-sm text-fg">{r.action}</p>
                  <p className="text-xs text-fg-muted">Because: {r.because}</p>
                  <p className="text-xs text-fg-muted">
                    <strong className="font-medium">What it is worth:</strong> {r.impact.text}
                  </p>
                  {r.experiment ? (
                    <details className="text-xs text-fg-muted">
                      <summary className="cursor-pointer">A test you could run</summary>
                      <ul className="mt-1 list-disc space-y-0.5 pl-5">
                        <li>Idea: {r.experiment.hypothesis}</li>
                        <li>Change: {r.experiment.change}</li>
                        <li>Measure: {r.experiment.measure}</li>
                      </ul>
                    </details>
                  ) : null}
                </Card>
              ))}
            </section>
          ) : null}

          {report.findings.length > 0 ? (
            <Card className="space-y-2 p-4">
              <h2 className="font-medium text-fg">The evidence</h2>
              <ul className="space-y-3 text-sm">
                {report.findings.map((f) => (
                  <li key={f.id} className="border-b border-border pb-2 last:border-0">
                    <p className="text-fg">{f.statement}</p>
                    <p className="text-xs text-fg-muted">
                      {f.facts.map((x) => `${x.label}: ${x.value}${x.of !== null ? ` of ${x.of}` : ""}`).join(" · ")}
                    </p>
                    <p className="text-xs text-fg-muted">Rule: {f.rule}</p>
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}

          {report.insufficient.length > 0 ? (
            <Card className="space-y-2 p-4">
              <h2 className="font-medium text-fg">Not enough data yet</h2>
              <p className="text-xs text-fg-muted">
                Nothing is concluded from too little. These get clearer as you send more.
              </p>
              <ul className="space-y-1 text-sm text-fg-muted">
                {report.insufficient.map((i) => (
                  <li key={i.area}>
                    {AREA_WORDS[i.area] ?? i.area}: {i.what} ({i.have} so far, {i.need} needed)
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}

          <Card className="space-y-2 p-4">
            <h2 className="font-medium text-fg">What this does not look at</h2>
            <ul className="space-y-1 text-sm text-fg-muted">
              {report.not_assessed.map((n) => (
                <li key={n.area}>
                  <span className="text-fg">{AREA_WORDS[n.area] ?? n.area}:</span> {n.reason}
                </li>
              ))}
            </ul>
          </Card>
        </>
      ) : isLoading ? null : (
        <Card className="p-4 text-sm text-fg-muted">
          No report yet. Press the button and it will read your prospects, messages, replies and
          meetings.
        </Card>
      )}
    </div>
  );
}
