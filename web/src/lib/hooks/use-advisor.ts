"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";

export interface AdvisorFinding {
  id: string;
  area: string;
  severity: "high" | "medium" | "low" | "info";
  statement: string;
  facts: { label: string; value: number; of: number | null }[];
  rule: string;
}

export interface AdvisorRecommendation {
  finding_id: string;
  area: string;
  severity: string;
  because: string;
  action: string;
  impact: { kind: "arithmetic" | "none"; text: string };
  experiment: { hypothesis: string; change: string; measure: string } | null;
  worded_by: "playbook" | "ai";
}

export interface AdvisorReport {
  id: string;
  created_at: string;
  saved_copy: boolean;
  mode: "setup" | "performance";
  summary: string;
  findings: AdvisorFinding[];
  recommendations: AdvisorRecommendation[];
  insufficient: { area: string; what: string; have: number; need: number }[];
  not_assessed: { area: string; reason: string }[];
  ai_used: boolean;
  ai_note: string;
}

const KEY = ["advisor-report"] as const;

export function useAdvisorReport() {
  return useQuery({
    queryKey: KEY,
    queryFn: () => apiFetch<{ report: AdvisorReport | null }>("/api/v1/advisor/report"),
  });
}

export function useAskAdvisor() {
  const queryClient = useQueryClient();
  return useMutation<{ report: AdvisorReport }, Error, boolean>({
    mutationFn: (refresh) =>
      apiFetch("/api/v1/advisor/report", { method: "POST", body: { refresh } }),
    onSuccess: (data) => queryClient.setQueryData(KEY, data),
  });
}
