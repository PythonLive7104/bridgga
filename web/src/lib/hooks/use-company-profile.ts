"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as React from "react";

import { apiFetch } from "@/lib/api/client";
import type { CompanyProfile, CompanyProfileField } from "@/lib/api/types";
import { ONBOARDING_QUERY_KEY } from "@/lib/hooks/use-onboarding";

export const COMPANY_PROFILE_QUERY_KEY = ["company-profile"] as const;

const BASE = "/api/v1/intelligence/company-profile";

/** The fields the customer writes about themselves; no analysis touches them. */
export type SellerField =
  | "seller_kind"
  | "freelancer_services"
  | "freelancer_rate_note"
  | "freelancer_availability"
  | "freelancer_proof";

/**
 * The organization's company profile, with the mutations that edit it.
 *
 * Analysis is queued on the server -- it crawls several pages and makes an
 * advanced-tier model call, far longer than a request should stay open -- so
 * this polls while the status is `analyzing` and stops as soon as it is not.
 * Polling only in that state keeps an idle dashboard quiet.
 */
export function useCompanyProfile() {
  const queryClient = useQueryClient();

  const query = useQuery({
    queryKey: COMPANY_PROFILE_QUERY_KEY,
    queryFn: () => apiFetch<CompanyProfile>(BASE),
    refetchInterval: (q) => (q.state.data?.status === "analyzing" ? 2500 : false),
  });

  /**
   * The onboarding wizard picks its step from a separate query that is
   * derived from these same records. Anything that changes the profile has to
   * refresh it too, or the wizard keeps showing a step that is already done.
   */
  const refreshOnboarding = () =>
    queryClient.invalidateQueries({ queryKey: ONBOARDING_QUERY_KEY });

  // Analysis finishes in a background job, long after the request that started
  // it returned. The status changing is the only signal the page gets.
  const status = query.data?.status;
  React.useEffect(() => {
    if (status) void refreshOnboarding();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status]);

  /** Replace the cache from a mutation response rather than refetching. */
  const absorb = (profile: CompanyProfile) => {
    queryClient.setQueryData(COMPANY_PROFILE_QUERY_KEY, profile);
    void refreshOnboarding();
  };

  const analyze = useMutation({
    mutationFn: (website?: string) =>
      apiFetch<CompanyProfile>(`${BASE}/analyze`, {
        method: "POST",
        body: website ? { website } : {},
      }),
    // The response is the profile as it was *before* the queued job runs, so
    // this invalidates rather than absorbing: the next fetch picks up the
    // `analyzing` status and the poll above takes over.
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: COMPANY_PROFILE_QUERY_KEY }),
  });

  const save = useMutation({
    mutationFn: (
      changes: Partial<Record<CompanyProfileField | "website" | SellerField, unknown>>,
    ) => apiFetch<CompanyProfile>(BASE, { method: "PATCH", body: changes }),
    onSuccess: absorb,
  });

  const reset = useMutation({
    mutationFn: (fields: CompanyProfileField[]) =>
      apiFetch<CompanyProfile>(`${BASE}/reset`, { method: "POST", body: { fields } }),
    onSuccess: absorb,
  });

  const confirm = useMutation({
    mutationFn: () => apiFetch<CompanyProfile>(`${BASE}/confirm`, { method: "POST" }),
    onSuccess: absorb,
  });

  return {
    ...query,
    profile: query.data,
    isAnalyzing: query.data?.status === "analyzing" || analyze.isPending,
    analyze,
    save,
    reset,
    confirm,
  };
}
