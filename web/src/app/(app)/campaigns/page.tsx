"use client";

import { AlertTriangle, Mail, Pause, Send, Square } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import type { Campaign, CampaignStatus } from "@/lib/api/types";
import { useCampaigns } from "@/lib/hooks/use-campaigns";
import { cn } from "@/lib/utils";

/**
 * The campaign list (PRD section 36).
 *
 * **What a campaign row shows is the audience, not the volume.** Section 8.8
 * forbids message count as a headline number, and a list is the most tempting
 * place to put one -- "1,240 sent" is the biggest number available and the
 * one a reader would rank by. So a row says who is in the campaign and what
 * state it is in, and the message counts live inside, next to the outcomes
 * they are diagnostic of.
 *
 * **A draft that cannot launch says so here.** The reasons come from the
 * server's own pre-launch checks, so the list and the panel cannot disagree
 * about whether a campaign is ready.
 */

const STATUS_TONE: Record<CampaignStatus, "hot" | "warm" | "cold" | "neutral"> = {
  draft: "neutral",
  scheduled: "warm",
  running: "hot",
  paused: "warm",
  completed: "cold",
  stopped: "cold",
};

const STATUS_LABEL: Record<CampaignStatus, string> = {
  draft: "Draft",
  scheduled: "Scheduled",
  running: "Running",
  paused: "Paused",
  completed: "Finished",
  stopped: "Stopped",
};

const STATUS_ICON: Record<string, React.ComponentType<{ className?: string }>> = {
  running: Send,
  paused: Pause,
  stopped: Square,
};

function CampaignRow({ campaign }: { campaign: Campaign }) {
  const Icon = STATUS_ICON[campaign.status] ?? Mail;
  const blocked = campaign.status === "draft" && campaign.problems.length > 0;

  return (
    <Link
      href={`/campaigns/${campaign.id}`}
      className={cn(
        "block rounded-xl border border-border bg-surface p-4 transition",
        "hover:border-border-strong hover:shadow-sm",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Icon className="size-4 shrink-0 text-fg-subtle" aria-hidden />
            <h3 className="truncate font-medium text-fg">{campaign.name}</h3>
          </div>
          <p className="mt-1 text-sm text-fg-subtle">
            {campaign.enrolled === 0
              ? "Nobody enrolled yet"
              : `${campaign.enrolled.toLocaleString()} ${
                  campaign.enrolled === 1 ? "person" : "people"
                }`}
            {campaign.steps.length > 0
              ? ` · ${campaign.steps.length} ${
                  campaign.steps.length === 1 ? "message" : "messages"
                } in the sequence`
              : " · no messages written"}
          </p>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <Badge tone={STATUS_TONE[campaign.status]}>
            {STATUS_LABEL[campaign.status]}
          </Badge>
        </div>
      </div>

      {blocked ? (
        <p className="mt-3 flex items-start gap-2 text-sm text-signal-warm">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span>{campaign.problems[0]}</span>
        </p>
      ) : null}

      {campaign.stop_reason ? (
        <p className="mt-3 text-sm text-fg-subtle">Stopped: {campaign.stop_reason}</p>
      ) : null}
    </Link>
  );
}

export default function CampaignsPage() {
  const { campaigns, isLoading, isError } = useCampaigns();

  return (
    <div className="mx-auto w-full max-w-4xl px-4 py-8">
      <header className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight text-fg">Campaigns</h1>
        <p className="mt-1 text-sm text-fg-subtle">Nothing sends until you approve it.</p>
      </header>

      {isLoading ? (
        <div className="space-y-3" aria-busy>
          {[0, 1, 2].map((row) => (
            <div
              key={row}
              className="h-24 animate-pulse rounded-xl border border-border bg-surface-subtle"
            />
          ))}
        </div>
      ) : isError ? (
        <Card>
          <CardContent>
            <p className="text-sm text-negative">
              Could not load campaigns. Refresh to try again.
            </p>
          </CardContent>
        </Card>
      ) : campaigns.length === 0 ? (
        <EmptyState
          title="No campaigns yet"
          description={
            "A campaign needs an audience, a mailbox to send from, and at " +
            "least one message. You will see an estimate and any compliance " +
            "warnings before anything goes out."
          }
        />
      ) : (
        <div className="space-y-3">
          {campaigns.map((campaign) => (
            <CampaignRow key={campaign.id} campaign={campaign} />
          ))}
        </div>
      )}
    </div>
  );
}
