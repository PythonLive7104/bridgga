"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { StatTile } from "@/components/ui/stat-tile";
import { useAgentOverview } from "@/lib/hooks/use-agent";
import { cn } from "@/lib/utils";

type Mode = "manual" | "copilot" | "autopilot";

const MODES: Mode[] = ["manual", "copilot", "autopilot"];

export default function AgentPage() {
  const t = useTranslations("agent");
  const { data, isLoading } = useAgentOverview();
  const [mode, setMode] = React.useState<Mode>("copilot");

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <header>
        <h1 className="text-xl font-semibold text-fg">{t("title")}</h1>
        <p className="text-sm text-fg-muted">{t("intro")}</p>
      </header>

      <div
        role="tablist"
        aria-label={t("modeAria")}
        className="grid gap-2 sm:grid-cols-3"
      >
        {MODES.map((id) => (
          <button
            key={id}
            role="tab"
            aria-selected={mode === id}
            onClick={() => setMode(id)}
            className={cn(
              "rounded-lg border p-3 text-left transition-colors",
              mode === id
                ? "border-accent bg-accent-subtle"
                : "border-border bg-bg hover:bg-bg-subtle",
            )}
          >
            <span className="flex items-center gap-2 text-sm font-medium text-fg">
              {t(`mode.${id}`)}
              {id === "copilot" ? <Badge tone="accent">{t("inUse")}</Badge> : null}
              {id === "autopilot" ? <Badge>{t("locked")}</Badge> : null}
            </span>
            <span className="text-xs text-fg-muted">{t(`short.${id}`)}</span>
          </button>
        ))}
      </div>

      {mode === "manual" ? (
        <ModeNote title={t("manualTitle")}>{t("manualBody")}</ModeNote>
      ) : null}

      {mode === "copilot" ? (
        <ModeNote title={t("copilotTitle")}>{t("copilotBody")}</ModeNote>
      ) : null}

      {mode === "autopilot" ? (
        <section className="space-y-3">
          <ModeNote title={t("autopilotTitle")}>{t("autopilotBody")}</ModeNote>
          <Card>
            <CardContent className="divide-y divide-border p-0">
              {(data?.autopilot_requirements ?? []).map((item) => (
                <div
                  key={item.key}
                  className="flex items-start justify-between gap-4 p-4"
                >
                  <div>
                    <p className="text-sm font-medium text-fg">{item.label}</p>
                    <p className="mt-0.5 text-xs text-fg-muted">{item.detail}</p>
                  </div>
                  <Badge tone={item.status === "built" ? "positive" : "neutral"}>
                    {item.status === "built" ? t("ready") : t("notBuilt")}
                  </Badge>
                </div>
              ))}
              {isLoading ? (
                <p className="p-4 text-sm text-fg-muted">{t("loading")}</p>
              ) : null}
            </CardContent>
          </Card>
        </section>
      ) : null}

      {data ? (
        <>
          <div className="grid gap-3 sm:grid-cols-4">
            <StatTile label={t("waiting")} value={String(data.counts.needs_response)} />
            <StatTile label={t("read")} value={String(data.counts.classified)} />
            <StatTile label={t("draftsReady")} value={String(data.counts.drafts_ready)} />
            <StatTile
              label={t("draftsRefused")}
              value={String(data.counts.drafts_refused)}
              hint={t("unsafe")}
            />
          </div>

          <section className="space-y-2">
            <h2 className="text-sm font-semibold text-fg">{t("queueTitle")}</h2>
            {data.queue.length === 0 ? (
              <Card>
                <CardContent className="p-5 text-sm text-fg-muted">
                  {t("queueEmpty")}
                </CardContent>
              </Card>
            ) : (
              <Card>
                <CardContent className="divide-y divide-border p-0">
                  {data.queue.map((item) => (
                    <Link
                      key={item.id}
                      href={`/inbox?thread=${item.id}`}
                      className="flex items-start justify-between gap-4 p-4 hover:bg-bg-subtle"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-fg">
                          {item.person_name}
                          {item.company_name ? ` · ${item.company_name}` : ""}
                        </p>
                        <p className="truncate text-xs text-fg-muted">
                          {item.what_they_want || item.subject || t("noSummary")}
                        </p>
                      </div>
                      <div className="flex shrink-0 flex-col items-end gap-1 text-xs">
                        <span className="text-fg">
                          {item.next_action
                            ? t.has(`nextAction.${item.next_action}`)
                              ? t(`nextAction.${item.next_action}`)
                              : item.next_action
                            : t("noBrief")}
                        </span>
                        <span className="text-fg-muted">
                          {item.draft_refused
                            ? t("draftRefused")
                            : item.has_draft
                              ? t("draftReady")
                              : t("noDraft")}
                        </span>
                      </div>
                    </Link>
                  ))}
                </CardContent>
              </Card>
            )}
          </section>
        </>
      ) : null}
    </div>
  );
}

function ModeNote({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <Card>
      <CardContent className="p-4">
        <p className="text-sm font-medium text-fg">{title}</p>
        <p className="mt-1 text-sm text-fg-muted">{children}</p>
      </CardContent>
    </Card>
  );
}
