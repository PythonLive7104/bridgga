"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type {
  CampaignAnalytics,
  DashboardPayload,
  MetricSeries,
  MetricsPayload,
} from "@/lib/api/types";

export const ANALYTICS_QUERY_KEY = ["analytics"] as const;

/**
 * Section 116's dashboard in one request.
 *
 * The payload is **ordered**: `headline` holds outcomes in the PRD's own
 * order and nothing else goes in it. Render the fields in sequence and the
 * hierarchy section 8.8 requires comes for free; reorder them and you are
 * deciding to put message volume above revenue.
 */
export function useDashboard() {
  return useQuery({
    queryKey: [...ANALYTICS_QUERY_KEY, "dashboard"],
    queryFn: () => apiFetch<DashboardPayload>("/api/v1/analytics/dashboard"),
    placeholderData: keepPreviousData,
  });
}

/**
 * Every section 47 metric, including the ones with no source.
 *
 * Those are returned rather than omitted, each with its reason — dropping
 * them would make the screen look complete.
 */
export function useMetrics() {
  return useQuery({
    queryKey: [...ANALYTICS_QUERY_KEY, "metrics"],
    queryFn: () => apiFetch<MetricsPayload>("/api/v1/analytics/metrics"),
    placeholderData: keepPreviousData,
  });
}

/**
 * One metric over time.
 *
 * Days with no snapshot are absent, not zero. A missing day means the metric
 * could not be measured then — do not join a line across it.
 */
export function useMetricSeries(metric: string, days = 30) {
  return useQuery({
    queryKey: [...ANALYTICS_QUERY_KEY, "series", metric, days],
    queryFn: () =>
      apiFetch<MetricSeries>("/api/v1/analytics/series", {
        searchParams: { metric, days },
      }),
    enabled: Boolean(metric),
  });
}

/** Section 118's view of one campaign, already ordered by what matters. */
export function useCampaignAnalytics(id: string | undefined) {
  return useQuery({
    queryKey: [...ANALYTICS_QUERY_KEY, "campaign", id],
    queryFn: () => apiFetch<CampaignAnalytics>(`/api/v1/campaigns/${id}/analytics`),
    enabled: Boolean(id),
  });
}
