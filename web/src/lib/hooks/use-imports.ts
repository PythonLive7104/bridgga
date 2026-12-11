"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";

export interface ImportJob {
  id: string;
  original_filename: string;
  status:
    "pending" | "ready" | "running" | "completed" | "partial" | "failed" | "cancelled";
  column_mapping: Record<string, string>;
  detected_headers: string[];
  sample_rows: Record<string, string>[];
  summary: Record<string, number>;
  errors: { row?: number; message?: string }[] | Record<string, unknown>;
  error_message: string;
}

export function useImportFields() {
  return useQuery({
    queryKey: ["import-fields"],
    queryFn: () => apiFetch<Record<string, string>>("/api/v1/leads/imports/fields"),
    staleTime: Infinity,
  });
}

export function useUploadImport() {
  return useMutation<ImportJob, Error, File>({
    mutationFn: (file) => {
      const body = new FormData();
      body.append("file", file);
      return apiFetch<ImportJob>("/api/v1/leads/imports", { method: "POST", body });
    },
  });
}

export function useStartImport() {
  const queryClient = useQueryClient();
  return useMutation<ImportJob, Error, { id: string; mapping: Record<string, string> }>({
    mutationFn: ({ id, mapping }) =>
      apiFetch<ImportJob>(`/api/v1/leads/imports/${id}/start`, {
        method: "POST",
        body: { column_mapping: mapping },
      }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["prospects"] }),
  });
}

export function useImportJob(id: string | null) {
  return useQuery({
    queryKey: ["import-job", id],
    enabled: id !== null,
    queryFn: () => apiFetch<ImportJob>(`/api/v1/leads/imports/${id}`),
    refetchInterval: (q) => {
      const s = q.state.data?.status;
      return s === "running" || s === "ready" ? 2_000 : false;
    },
  });
}
