"use client";

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { apiFetch, type Paginated } from "@/lib/api/client";
import type {
  Campaign,
  CampaignEnrollment,
  CampaignMessage,
  PreLaunchPanel,
} from "@/lib/api/types";

export const CAMPAIGNS_QUERY_KEY = ["campaigns"] as const;

export function useCampaigns(status?: string) {
  const result = useQuery({
    queryKey: [...CAMPAIGNS_QUERY_KEY, { status }],
    queryFn: () =>
      apiFetch<Paginated<Campaign> & { count: number }>("/api/v1/campaigns", {
        searchParams: status ? { status } : undefined,
      }),
    placeholderData: keepPreviousData,
  });

  return {
    ...result,
    campaigns: result.data?.results ?? [],
    total: result.data?.count ?? 0,
  };
}

export function useCampaign(id: string | undefined) {
  return useQuery({
    queryKey: [...CAMPAIGNS_QUERY_KEY, id],
    queryFn: () => apiFetch<Campaign>(`/api/v1/campaigns/${id}`),
    enabled: Boolean(id),
  });
}

/**
 * The pre-launch panel (PRD section 36).
 *
 * `withSamples` is false by default and the screen opts in once. Each sample
 * is a paid model call, so a panel that refetched them on every window focus
 * would quietly bill the customer for looking at the page.
 */
export function usePreLaunch(id: string | undefined, withSamples = false) {
  return useQuery({
    queryKey: [...CAMPAIGNS_QUERY_KEY, id, "pre-launch", withSamples],
    queryFn: () =>
      apiFetch<PreLaunchPanel>(`/api/v1/campaigns/${id}/pre-launch`, {
        searchParams: { samples: withSamples ? "true" : "false" },
      }),
    enabled: Boolean(id),
    refetchOnWindowFocus: false,
    staleTime: withSamples ? Infinity : 30_000,
  });
}

export function useCampaignEnrollments(id: string | undefined) {
  const result = useQuery({
    queryKey: [...CAMPAIGNS_QUERY_KEY, id, "enrollments"],
    queryFn: () =>
      apiFetch<Paginated<CampaignEnrollment> & { count: number }>(
        `/api/v1/campaigns/${id}/enrollments`,
      ),
    enabled: Boolean(id),
  });
  return {
    ...result,
    enrollments: result.data?.results ?? [],
    total: result.data?.count ?? 0,
  };
}

export function useCampaignMessages(id: string | undefined) {
  const result = useQuery({
    queryKey: [...CAMPAIGNS_QUERY_KEY, id, "messages"],
    queryFn: () =>
      apiFetch<Paginated<CampaignMessage> & { count: number }>(
        `/api/v1/campaigns/${id}/messages`,
      ),
    enabled: Boolean(id),
  });
  return {
    ...result,
    messages: result.data?.results ?? [],
    total: result.data?.count ?? 0,
  };
}

function useCampaignAction(id: string | undefined, path: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (reason?: string) =>
      apiFetch<Campaign>(`/api/v1/campaigns/${id}/${path}`, {
        method: "POST",
        body: reason ? { reason } : undefined,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: CAMPAIGNS_QUERY_KEY });
    },
  });
}

/** Starting a campaign is a deliberate act by a person (PRD section 8.4). */
export function useLaunchCampaign(id: string | undefined) {
  return useCampaignAction(id, "launch");
}

export function usePauseCampaign(id: string | undefined) {
  return useCampaignAction(id, "pause");
}

export function useStopCampaign(id: string | undefined) {
  return useCampaignAction(id, "stop");
}

export function useApproveMessage() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (messageId: string) =>
      apiFetch<CampaignMessage>(`/api/v1/campaign-messages/${messageId}/approve`, {
        method: "POST",
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: CAMPAIGNS_QUERY_KEY });
    },
  });
}
