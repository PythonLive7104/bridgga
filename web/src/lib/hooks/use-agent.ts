"use client";

import { useQuery } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type { ReplyCategory } from "@/lib/api/types";

export interface AgentQueueItem {
  id: string;
  person_name: string;
  company_name: string;
  subject: string;
  latest_category: ReplyCategory | "";
  what_they_want: string;
  next_action: string;
  has_draft: boolean;
  draft_refused: boolean;
  briefed: boolean;
  last_inbound_at: string | null;
}

export interface AutopilotRequirement {
  key: string;
  label: string;
  status: "built" | "not_built";
  detail: string;
}

export interface AgentOverview {
  mode: "copilot";
  autopilot_available: boolean;
  counts: {
    open_threads: number;
    needs_response: number;
    briefed: number;
    drafts_ready: number;
    drafts_refused: number;
    classified: number;
  };
  queue: AgentQueueItem[];
  autopilot_requirements: AutopilotRequirement[];
}

/** A plain read. It never calls a model, so refreshing it costs nothing. */
export function useAgentOverview() {
  return useQuery({
    queryKey: ["agent", "overview"],
    queryFn: () => apiFetch<AgentOverview>("/api/v1/agent/overview"),
  });
}
