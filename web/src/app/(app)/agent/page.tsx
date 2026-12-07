"use client";

import Link from "next/link";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { StatTile } from "@/components/ui/stat-tile";
import { useAgentOverview } from "@/lib/hooks/use-agent";
import { cn } from "@/lib/utils";

type Mode = "manual" | "copilot" | "autopilot";

const MODES: { id: Mode; name: string; short: string }[] = [
  { id: "manual", name: "Manual", short: "Advice only" },
  { id: "copilot", name: "Copilot", short: "Drafts for you to approve" },
  { id: "autopilot", name: "Autopilot", short: "Not available yet" },
];

const NEXT_ACTION: Record<string, string> = {
  reply: "Reply",
  answer_question: "Answer their question",
  propose_time: "Suggest a time",
  reroute: "Pass to the right person",
  wait: "Wait",
  close: "Close it",
  needs_a_human: "Needs you",
};

export default function AgentPage() {
  const { data, isLoading } = useAgentOverview();
  const [mode, setMode] = React.useState<Mode>("copilot");

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <header>
        <h1 className="text-xl font-semibold text-fg">AI Sales Agent</h1>
        <p className="text-sm text-fg-muted">
          The agent reads each reply, says what the person wants, suggests what to do next, and
          writes a draft for you. You read it, change it and send it yourself. It never sends
          anything on its own.
        </p>
      </header>

      <div role="tablist" aria-label="Agent mode" className="grid gap-2 sm:grid-cols-3">
        {MODES.map((m) => (
          <button
            key={m.id}
            role="tab"
            aria-selected={mode === m.id}
            onClick={() => setMode(m.id)}
            className={cn(
              "rounded-lg border p-3 text-left transition-colors",
              mode === m.id
                ? "border-accent bg-accent-subtle"
                : "border-border bg-bg hover:bg-bg-subtle",
            )}
          >
            <span className="flex items-center gap-2 text-sm font-medium text-fg">
              {m.name}
              {m.id === "copilot" ? <Badge tone="accent">In use</Badge> : null}
              {m.id === "autopilot" ? <Badge>Locked</Badge> : null}
            </span>
            <span className="text-xs text-fg-muted">{m.short}</span>
          </button>
        ))}
      </div>

      {mode === "manual" ? (
        <ModeNote title="Manual: advice only">
          Every reply is read and labelled, and each thread gets a summary and a suggested next
          step. Nothing is drafted for you. This is what you get on any thread before you press
          &ldquo;Write a brief&rdquo; in the inbox.
        </ModeNote>
      ) : null}

      {mode === "copilot" ? (
        <ModeNote title="Copilot: drafts for you to approve">
          Open a thread in the inbox and ask for a brief. You get a summary, the next step and a
          draft reply. The draft is thrown away if it quotes a price, offers a time, mentions an
          attachment or promises a discount, because you never authorised those. There is no Send
          button: you copy the draft and send it from your own mailbox.
        </ModeNote>
      ) : null}

      {mode === "autopilot" ? (
        <section className="space-y-3">
          <ModeNote title="Autopilot: not available yet">
            Autopilot would answer replies without you. We will not switch it on until all six
            things below exist, because an agent that talks to your customers unchecked can say
            things you never agreed to. None of them is built yet.
          </ModeNote>
          <Card>
            <CardContent className="divide-y divide-border p-0">
              {(data?.autopilot_requirements ?? []).map((item) => (
                <div key={item.key} className="flex items-start justify-between gap-4 p-4">
                  <div>
                    <p className="text-sm font-medium text-fg">{item.label}</p>
                    <p className="mt-0.5 text-xs text-fg-muted">{item.detail}</p>
                  </div>
                  <Badge tone={item.status === "built" ? "positive" : "neutral"}>
                    {item.status === "built" ? "Ready" : "Not built"}
                  </Badge>
                </div>
              ))}
              {isLoading ? <p className="p-4 text-sm text-fg-muted">Loading…</p> : null}
            </CardContent>
          </Card>
        </section>
      ) : null}

      {data ? (
        <>
          <div className="grid gap-3 sm:grid-cols-4">
            <StatTile label="Waiting for you" value={String(data.counts.needs_response)} />
            <StatTile label="Replies read" value={String(data.counts.classified)} />
            <StatTile label="Drafts ready" value={String(data.counts.drafts_ready)} />
            <StatTile
              label="Drafts refused"
              value={String(data.counts.drafts_refused)}
              hint="Unsafe to send"
            />
          </div>

          <section className="space-y-2">
            <h2 className="text-sm font-semibold text-fg">Replies waiting for you</h2>
            {data.queue.length === 0 ? (
              <Card>
                <CardContent className="p-5 text-sm text-fg-muted">
                  No replies are waiting. When somebody answers one of your emails, it appears
                  here.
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
                          {item.what_they_want || item.subject || "No summary yet"}
                        </p>
                      </div>
                      <div className="flex shrink-0 flex-col items-end gap-1 text-xs">
                        <span className="text-fg">
                          {item.next_action
                            ? (NEXT_ACTION[item.next_action] ?? item.next_action)
                            : "No brief yet"}
                        </span>
                        <span className="text-fg-muted">
                          {item.draft_refused
                            ? "Draft refused"
                            : item.has_draft
                              ? "Draft ready"
                              : "No draft"}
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
