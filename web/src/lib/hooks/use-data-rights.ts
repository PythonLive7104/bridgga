"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";

export interface DataExport {
  id: string;
  status: "queued" | "running" | "ready" | "failed" | "expired";
  size_bytes: number;
  counts: Record<string, number>;
  error: string;
  created_at: string;
  completed_at: string | null;
  expires_at: string | null;
  downloadable: boolean;
}

export interface DeletionState {
  scheduled: boolean;
  execute_after?: string;
  requested_by?: string;
}

const EXPORTS = ["data-exports"] as const;
const DELETION = ["data-deletion"] as const;

export function useExports() {
  const result = useQuery({
    queryKey: EXPORTS,
    queryFn: () =>
      apiFetch<{ results: DataExport[]; not_included: Record<string, string> }>(
        "/api/v1/data/exports",
      ),
    // While one is being built, look again soon; otherwise leave it alone.
    refetchInterval: (query) =>
      query.state.data?.results.some(
        (r) => r.status === "queued" || r.status === "running",
      )
        ? 3_000
        : false,
  });
  return {
    ...result,
    exports: result.data?.results ?? [],
    notIncluded: result.data?.not_included ?? {},
  };
}

export function useRequestExport() {
  const queryClient = useQueryClient();
  return useMutation<DataExport, Error, void>({
    mutationFn: () => apiFetch<DataExport>("/api/v1/data/exports", { method: "POST" }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: EXPORTS }),
  });
}

export function useDeletion() {
  return useQuery({
    queryKey: DELETION,
    queryFn: () => apiFetch<DeletionState>("/api/v1/data/deletion"),
  });
}

export function useScheduleDeletion() {
  const queryClient = useQueryClient();
  return useMutation<DeletionState, Error, string>({
    mutationFn: (confirm_name) =>
      apiFetch<DeletionState>("/api/v1/data/deletion", {
        method: "POST",
        body: { confirm_name },
      }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: DELETION }),
  });
}

export function useCancelDeletion() {
  const queryClient = useQueryClient();
  return useMutation<DeletionState, Error, void>({
    mutationFn: () =>
      apiFetch<DeletionState>("/api/v1/data/deletion", { method: "DELETE" }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: DELETION }),
  });
}

export function useDeleteAccount() {
  return useMutation<{ deleted: boolean }, Error, string>({
    mutationFn: (confirm_email) =>
      apiFetch("/api/v1/account/deletion", { method: "POST", body: { confirm_email } }),
  });
}
