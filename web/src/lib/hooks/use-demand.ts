"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, apiFetch } from "@/lib/api/client";

export interface DemandLead {
  who: string;
  place: string;
  need: string;
  quote: string;
  date_posted: string;
  closing_date: string;
  url: string;
  how_to_reach: string;
  /** A draft for customer searches; empty for freelance work. */
  message: string;
  /** False when the site would not let us read the page to check the quote. */
  checked: boolean;
}

export interface DemandSearch {
  id: string;
  kind: "customers" | "gigs";
  offer: string;
  place: string;
  status: "pending" | "completed" | "failed";
  results: DemandLead[];
  dropped: number;
  error_message: string;
  created_at: string;
}

export interface DemandStatus {
  paid: boolean;
  monthly_limit: number;
  month_left: number;
  searches_left: number;
}

export function useDemandStatus() {
  return useQuery({
    queryKey: ["demand-status"],
    queryFn: () => apiFetch<DemandStatus>("/api/v1/leads/needs/status"),
  });
}

export function useDemandSearches() {
  return useQuery({
    queryKey: ["demand-searches"],
    queryFn: () => apiFetch<{ results: DemandSearch[] }>("/api/v1/leads/needs"),
    // A search runs in the background for about a minute.
    refetchInterval: (query) =>
      query.state.data?.results.some((s) => s.status === "pending") ? 5_000 : false,
  });
}

export function useRunDemandSearch() {
  const queryClient = useQueryClient();
  return useMutation<DemandSearch, Error, { kind: string; offer: string; place: string }>(
    {
      mutationFn: (body) =>
        apiFetch<DemandSearch>("/api/v1/leads/needs/run", { method: "POST", body }),
      onSettled: () => {
        void queryClient.invalidateQueries({ queryKey: ["demand-searches"] });
        void queryClient.invalidateQueries({ queryKey: ["demand-status"] });
      },
    },
  );
}

export function demandErrorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.fieldErrors.detail?.[0] ?? error.message;
  return error instanceof Error ? error.message : "Something went wrong.";
}
