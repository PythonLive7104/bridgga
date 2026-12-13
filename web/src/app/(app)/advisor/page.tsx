"use client";

import { useLocale, useTranslations } from "next-intl";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useAdvisorReport, useAskAdvisor } from "@/lib/hooks/use-advisor";

export default function AdvisorPage() {
  const t = useTranslations("advisor");
  const locale = useLocale();
  const area = (key: string) => (t.has(`area.${key}`) ? t(`area.${key}`) : key);
  const severity = (key: string) =>
    t.has(`severity.${key}`) ? t(`severity.${key}`) : key;
  const { data, isLoading } = useAdvisorReport();
  const ask = useAskAdvisor();
  const report = ask.data?.report ?? data?.report ?? null;

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <header>
        <h1 className="text-xl font-semibold text-fg">{t("title")}</h1>
        <p className="text-sm text-fg-muted">{t("intro")}</p>
      </header>

      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => ask.mutate(false)} disabled={ask.isPending || isLoading}>
          {ask.isPending ? t("asking") : t("ask")}
        </Button>
        {report ? (
          <>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => ask.mutate(true)}
              disabled={ask.isPending}
            >
              {t("rerun")}
            </Button>
            <span className="text-xs text-fg-muted">
              {t(report.saved_copy ? "savedFrom" : "madeAt", {
                date: new Date(report.created_at).toLocaleString(locale),
              })}
            </span>
          </>
        ) : null}
      </div>
      {ask.isError ? <p className="text-sm text-negative">{ask.error.message}</p> : null}

      {report ? (
        <>
          <Card className="space-y-2 p-4">
            <h2 className="font-medium text-fg">
              {report.mode === "setup" ? t("setup") : t("diagnosis")}
            </h2>
            <p className="text-sm text-fg">{report.summary}</p>
            <p className="text-xs text-fg-muted">
              {report.ai_used ? t("aiUsed") : t("aiNot")}
              {report.ai_note ? ` ${report.ai_note}` : ""}
            </p>
          </Card>

          {report.recommendations.length > 0 ? (
            <section className="space-y-3">
              <h2 className="font-medium text-fg">{t("whatToDo")}</h2>
              {report.recommendations.map((r, i) => (
                <Card key={r.finding_id} className="space-y-2 p-4">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-semibold text-fg-muted">{i + 1}.</span>
                    <Badge>{severity(r.severity)}</Badge>
                    <span className="text-xs text-fg-muted">{area(r.area)}</span>
                  </div>
                  <p className="text-sm text-fg">{r.action}</p>
                  <p className="text-xs text-fg-muted">
                    {t("because", { text: r.because })}
                  </p>
                  <p className="text-xs text-fg-muted">
                    <strong className="font-medium">{t("worth")}</strong> {r.impact.text}
                  </p>
                  {r.experiment ? (
                    <details className="text-xs text-fg-muted">
                      <summary className="cursor-pointer">{t("test")}</summary>
                      <ul className="mt-1 list-disc space-y-0.5 pl-5">
                        <li>{t("idea", { text: r.experiment.hypothesis })}</li>
                        <li>{t("change", { text: r.experiment.change })}</li>
                        <li>{t("measure", { text: r.experiment.measure })}</li>
                      </ul>
                    </details>
                  ) : null}
                </Card>
              ))}
            </section>
          ) : null}

          {report.findings.length > 0 ? (
            <Card className="space-y-2 p-4">
              <h2 className="font-medium text-fg">{t("evidence")}</h2>
              <ul className="space-y-3 text-sm">
                {report.findings.map((f) => (
                  <li key={f.id} className="border-b border-border pb-2 last:border-0">
                    <p className="text-fg">{f.statement}</p>
                    <p className="text-xs text-fg-muted">
                      {f.facts
                        .map((x) =>
                          x.of !== null
                            ? t("factOf", { label: x.label, value: x.value, of: x.of })
                            : t("fact", { label: x.label, value: x.value }),
                        )
                        .join(" · ")}
                    </p>
                    <p className="text-xs text-fg-muted">{t("rule", { rule: f.rule })}</p>
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}

          {report.insufficient.length > 0 ? (
            <Card className="space-y-2 p-4">
              <h2 className="font-medium text-fg">{t("notEnough")}</h2>
              <p className="text-xs text-fg-muted">{t("notEnoughHint")}</p>
              <ul className="space-y-1 text-sm text-fg-muted">
                {report.insufficient.map((i) => (
                  <li key={i.area}>
                    {t("insufficientLine", {
                      area: area(i.area),
                      what: i.what,
                      have: i.have,
                      need: i.need,
                    })}
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}

          <Card className="space-y-2 p-4">
            <h2 className="font-medium text-fg">{t("notLooked")}</h2>
            <ul className="space-y-1 text-sm text-fg-muted">
              {report.not_assessed.map((n) => (
                <li key={n.area}>
                  <span className="text-fg">
                    {t("areaLabel", { area: area(n.area) })}
                  </span>{" "}
                  {n.reason}
                </li>
              ))}
            </ul>
          </Card>
        </>
      ) : isLoading ? null : (
        <Card className="p-4 text-sm text-fg-muted">{t("noReport")}</Card>
      )}
    </div>
  );
}
