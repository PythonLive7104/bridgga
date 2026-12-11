"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, apiFetch } from "@/lib/api/client";

export interface Website {
  id: string;
  website: string;
  company_name: string;
  status: string;
  is_active: boolean;
}

export const WEBSITES_QUERY_KEY = ["websites"] as const;
const BASE = "/api/v1/intelligence/websites";

/** The workspace's websites. Exactly one is active. */
export function useWebsites() {
  const query = useQuery({
    queryKey: WEBSITES_QUERY_KEY,
    queryFn: () =>
      apiFetch<{ results: Website[]; limit: number | null; plan: string }>(BASE),
  });
  const websites = query.data?.results ?? [];
  const limit = query.data?.limit ?? null;
  return {
    ...query,
    websites,
    active: websites.find((w) => w.is_active) ?? null,
    /** What the plan allows; null is unlimited. */
    limit,
    planName: query.data?.plan ?? "",
    atLimit: limit !== null && websites.length >= limit,
  };
}

/**
 * Everything the product shows -- company profile, ICPs, markets, the
 * onboarding path -- belongs to the active website, so a switch makes all of
 * it stale at once. Refetching every query is the honest response; picking
 * out the "affected" ones would miss one eventually.
 */
function useRefreshEverything() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries();
}

export function useAddWebsite() {
  const refresh = useRefreshEverything();
  return useMutation<Website, Error, string>({
    mutationFn: (website) =>
      apiFetch<Website>(BASE, { method: "POST", body: { website } }),
    onSuccess: () => void refresh(),
  });
}

export function useSwitchWebsite() {
  const refresh = useRefreshEverything();
  return useMutation<Website, Error, string>({
    mutationFn: (id) => apiFetch<Website>(`${BASE}/${id}`, { method: "POST" }),
    onSuccess: () => void refresh(),
  });
}

export function useRemoveWebsite() {
  const refresh = useRefreshEverything();
  return useMutation<void, Error, string>({
    mutationFn: (id) => apiFetch<void>(`${BASE}/${id}`, { method: "DELETE" }),
    onSuccess: () => void refresh(),
  });
}

/** The first message the server gave about a field, else the error's own. */
export function websiteErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return (
      error.fieldErrors.website?.[0] ?? error.fieldErrors.detail?.[0] ?? error.message
    );
  }
  return error instanceof Error ? error.message : "Something went wrong.";
}
