"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch, type Paginated } from "@/lib/api/client";

export interface Suppression {
  id: string;
  kind: string;
  value: string;
  scope: string;
  reason: string;
  source: string;
  notes: string;
  suppressed_at: string;
  is_removable: boolean;
  is_redacted: boolean;
  added_by: string | null;
}

const KEY = ["suppressions"] as const;

export function useSuppressions(search: string) {
  const result = useQuery({
    queryKey: [...KEY, search],
    queryFn: () =>
      apiFetch<Paginated<Suppression>>("/api/v1/compliance/suppressions", {
        searchParams: { search: search || undefined, page_size: 100 },
      }),
  });
  return {
    ...result,
    entries: result.data?.results ?? [],
    hasMore: Boolean(result.data?.next),
  };
}

export function useAddSuppression() {
  const queryClient = useQueryClient();
  return useMutation<
    Suppression,
    Error,
    { address: string; notes?: string; reason?: string }
  >({
    mutationFn: (body) =>
      apiFetch<Suppression>("/api/v1/compliance/suppressions", { method: "POST", body }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: KEY }),
  });
}

export function useRemoveSuppression() {
  const queryClient = useQueryClient();
  return useMutation<unknown, Error, string>({
    mutationFn: (id) =>
      apiFetch(`/api/v1/compliance/suppressions/${id}`, { method: "DELETE" }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: KEY }),
  });
}
