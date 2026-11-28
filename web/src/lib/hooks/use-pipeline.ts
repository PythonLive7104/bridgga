"use client";

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { apiFetch, type Paginated } from "@/lib/api/client";
import type { Board, Opportunity, Pipeline, StageChange, Task } from "@/lib/api/types";

export const PIPELINE_QUERY_KEY = ["pipeline"] as const;

/**
 * The organization's default pipeline, created on first use.
 *
 * A GET that creates on a miss. The alternative is every client POSTing a
 * nine-stage pipeline before it can draw a board, and getting the default
 * wrong. Creating it is idempotent and never overwrites an edited one.
 */
export function useDefaultPipeline() {
  return useQuery({
    queryKey: [...PIPELINE_QUERY_KEY, "default"],
    queryFn: () => apiFetch<Pipeline>("/api/v1/pipelines/default"),
  });
}

/**
 * The kanban: every stage, its cards, and what it is worth, in one request.
 *
 * Totals come from the server because they are aggregated across every
 * opportunity, not just the cards this page loaded -- a board that summed
 * what it could see would under-report the moment a column had more than
 * fifty deals in it.
 */
export function useBoard(pipelineId: string | undefined, options?: { mine?: boolean }) {
  return useQuery({
    queryKey: [...PIPELINE_QUERY_KEY, "board", pipelineId, options?.mine ?? false],
    queryFn: () =>
      apiFetch<Board>(`/api/v1/pipelines/${pipelineId}/board`, {
        searchParams: options?.mine ? { mine: "true" } : undefined,
      }),
    enabled: Boolean(pipelineId),
    placeholderData: keepPreviousData,
  });
}

export interface OpportunityFilters {
  stage?: string;
  open?: boolean;
  source?: string;
  search?: string;
  page?: number;
}

/** The table view. Page numbers, because it needs a total and a page four. */
export function useOpportunities(filters: OpportunityFilters = {}) {
  const result = useQuery({
    queryKey: [...PIPELINE_QUERY_KEY, "list", filters],
    queryFn: () =>
      apiFetch<Paginated<Opportunity> & { count: number }>("/api/v1/opportunities", {
        searchParams: {
          ...(filters.stage ? { stage__public_id: filters.stage } : {}),
          ...(filters.open === undefined
            ? {}
            : { closed_at__isnull: String(filters.open) }),
          ...(filters.source ? { source: filters.source } : {}),
          ...(filters.search ? { search: filters.search } : {}),
          ...(filters.page ? { page: filters.page } : {}),
        },
      }),
    placeholderData: keepPreviousData,
  });

  return {
    ...result,
    opportunities: result.data?.results ?? [],
    total: result.data?.count ?? 0,
  };
}

/**
 * Move a deal.
 *
 * Its own endpoint rather than a PATCH on `stage`, because a move has to
 * write history and stamp qualification the first time it happens, and a
 * field write would do neither.
 */
export function useMoveOpportunity() {
  const queryClient = useQueryClient();
  return useMutation<Opportunity, Error, { id: string; stage: string; note?: string }>({
    mutationFn: ({ id, stage, note }) =>
      apiFetch<Opportunity>(`/api/v1/opportunities/${id}/move`, {
        method: "POST",
        body: { stage, note: note ?? "" },
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: PIPELINE_QUERY_KEY });
    },
  });
}

export function useCloseOpportunity() {
  const queryClient = useQueryClient();
  return useMutation<Opportunity, Error, { id: string; won: boolean; reason?: string }>({
    mutationFn: ({ id, won, reason }) =>
      apiFetch<Opportunity>(`/api/v1/opportunities/${id}/${won ? "win" : "lose"}`, {
        method: "POST",
        body: { reason: reason ?? "" },
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: PIPELINE_QUERY_KEY });
    },
  });
}

/** Every move on one deal, newest first. Null `by_email` means a machine. */
export function useOpportunityHistory(id: string | undefined) {
  return useQuery({
    queryKey: [...PIPELINE_QUERY_KEY, id, "history"],
    queryFn: () => apiFetch<StageChange[]>(`/api/v1/opportunities/${id}/history`),
    enabled: Boolean(id),
  });
}

export function useOpportunityTasks(id: string | undefined) {
  return useQuery({
    queryKey: [...PIPELINE_QUERY_KEY, id, "tasks"],
    queryFn: () => apiFetch<Task[]>(`/api/v1/opportunities/${id}/tasks`),
    enabled: Boolean(id),
  });
}

export function useAddTask(opportunityId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation<Task, Error, { title: string; due_on?: string | null }>({
    mutationFn: (body) =>
      apiFetch<Task>(`/api/v1/opportunities/${opportunityId}/tasks`, {
        method: "POST",
        body,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: PIPELINE_QUERY_KEY });
    },
  });
}

export function useCompleteTask() {
  const queryClient = useQueryClient();
  return useMutation<Task, Error, { id: string; done: boolean }>({
    mutationFn: ({ id, done }) =>
      apiFetch<Task>(`/api/v1/tasks/${id}/${done ? "done" : "reopen"}`, {
        method: "POST",
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: PIPELINE_QUERY_KEY });
    },
  });
}
