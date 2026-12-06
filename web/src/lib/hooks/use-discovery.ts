"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";

export interface DiscoveryStatus {
  available: boolean;
  reason?: string;
  provider?: string;
  is_sample?: boolean;
  max_per_run?: number;
}

export interface DiscoveryRun {
  id: string;
  provider: string;
  is_sample: boolean;
  status: "completed" | "failed";
  requested: number;
  returned: number;
  added: number;
  already_known: number;
  rejected: number;
  error_message: string;
}

export function useDiscoveryStatus() {
  return useQuery({
    queryKey: ["discovery-status"],
    queryFn: () => apiFetch<DiscoveryStatus>("/api/v1/leads/discovery/status"),
    staleTime: 60_000,
  });
}

export function useRunDiscovery() {
  const queryClient = useQueryClient();
  return useMutation<DiscoveryRun, Error, { limit?: number }>({
    mutationFn: (body) =>
      apiFetch<DiscoveryRun>("/api/v1/leads/discovery/run", { method: "POST", body }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["prospects"] }),
  });
}
