"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";

export interface BillingPlan {
  tier: string;
  name: string;
  description: string;
  amount_minor: number;
  currency: string;
  included_credits: number;
  max_seats: number | null;
  max_workspaces: number | null;
  max_websites: number | null;
  max_prospects_per_month: number | null;
  ai_monthly_cap_minor: number | null;
  action: "current" | "upgrade" | "downgrade" | "unavailable";
  due_now_minor: number | null;
}

export interface BillingPayment {
  id: string;
  kind: string;
  status: "pending" | "succeeded" | "failed" | "expired" | "mismatch" | "refunded";
  plan: string;
  description: string;
  amount_minor: number;
  currency: string;
  created_at: string;
  paid_at: string | null;
  receipt_number: string;
  failure_reason: string;
  pay_url: string;
}

export interface BillingOverview {
  payments_enabled: boolean;
  subscription: {
    plan: string;
    plan_name: string;
    status: string;
    current_period_end: string | null;
    cancel_at_period_end: boolean;
    pending_plan: string | null;
    grace_ends_at: string | null;
  } | null;
  card: {
    brand: string;
    last4: string;
    exp_month: number | null;
    exp_year: number | null;
  } | null;
  profile: {
    legal_name: string;
    billing_email: string;
    tax_id: string;
    address: string;
    country: string;
  };
  plans: BillingPlan[];
  payments: BillingPayment[];
  notes: string[];
}

const KEY = ["billing-overview"] as const;

export function useBilling() {
  return useQuery({
    queryKey: KEY,
    queryFn: () => apiFetch<BillingOverview>("/api/v1/billing/overview"),
    // Coming back from the payment page the confirmation can still be on its way.
    refetchInterval: (q) =>
      q.state.data?.payments.some((p) => p.status === "pending") ? 10_000 : false,
  });
}

export function useChangePlan() {
  const queryClient = useQueryClient();
  return useMutation<
    { scheduled: boolean; checkout_url?: string; takes_effect?: string },
    Error,
    string
  >({
    mutationFn: (plan) =>
      apiFetch("/api/v1/billing/change-plan", { method: "POST", body: { plan } }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: KEY }),
  });
}

export function useCancelSubscription() {
  const queryClient = useQueryClient();
  return useMutation<unknown, Error, "cancel" | "resume">({
    mutationFn: (what) =>
      apiFetch("/api/v1/billing/cancel", {
        method: what === "cancel" ? "POST" : "DELETE",
      }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: KEY }),
  });
}

export function useSaveBillingProfile() {
  const queryClient = useQueryClient();
  return useMutation<unknown, Error, Partial<BillingOverview["profile"]>>({
    mutationFn: (body) => apiFetch("/api/v1/billing/profile", { method: "PATCH", body }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: KEY }),
  });
}
