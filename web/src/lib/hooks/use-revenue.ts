"use client";

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { apiFetch, type Paginated } from "@/lib/api/client";
import type {
  Customer,
  Deal,
  DealChain,
  Opportunity,
  RevenueEventRow,
  RevenueReport,
} from "@/lib/api/types";

export const REVENUE_QUERY_KEY = ["revenue"] as const;

/**
 * Section 46's question in one request: which campaigns are generating money.
 *
 * One endpoint because the answer is one table whose parts only mean
 * anything read together — the per-campaign rows are misleading without the
 * unattributed row, and the cost figures are misleading without the basis
 * that says what they exclude.
 */
export function useRevenueReport() {
  return useQuery({
    queryKey: [...REVENUE_QUERY_KEY, "report"],
    queryFn: () => apiFetch<RevenueReport>("/api/v1/revenue/report"),
    placeholderData: keepPreviousData,
  });
}

export function useDeals(filters: { kind?: string; status?: string } = {}) {
  const result = useQuery({
    queryKey: [...REVENUE_QUERY_KEY, "deals", filters],
    queryFn: () =>
      apiFetch<Paginated<Deal> & { count: number }>("/api/v1/deals", {
        searchParams: {
          ...(filters.kind ? { kind: filters.kind } : {}),
          ...(filters.status ? { status: filters.status } : {}),
        },
      }),
    placeholderData: keepPreviousData,
  });
  return { ...result, deals: result.data?.results ?? [], total: result.data?.count ?? 0 };
}

/**
 * Won opportunities with no deal recorded yet.
 *
 * Work owed, not filled in from the estimate. A board that quietly turned a
 * drag into a signed agreement would make every revenue figure downstream a
 * report of what somebody hoped.
 */
export function useDealsAwaiting() {
  return useQuery({
    queryKey: [...REVENUE_QUERY_KEY, "awaiting"],
    queryFn: () => apiFetch<Opportunity[]>("/api/v1/deals/awaiting"),
  });
}

export function useCustomers(status?: string) {
  const result = useQuery({
    queryKey: [...REVENUE_QUERY_KEY, "customers", status],
    queryFn: () =>
      apiFetch<Paginated<Customer> & { count: number }>("/api/v1/customers", {
        searchParams: status ? { status } : undefined,
      }),
    placeholderData: keepPreviousData,
  });
  return {
    ...result,
    customers: result.data?.results ?? [],
    total: result.data?.count ?? 0,
  };
}

/** Record an agreement. The amount is required — an estimate is not one. */
export function useSignDeal() {
  const queryClient = useQueryClient();
  return useMutation<
    Deal,
    Error,
    { opportunity: string; amount_minor: number; currency: string; name?: string }
  >({
    mutationFn: (body) => apiFetch<Deal>("/api/v1/deals", { method: "POST", body }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: REVENUE_QUERY_KEY });
    },
  });
}

/** Append one movement of money. A refund is a negative amount. */
export function useRecordRevenue(dealId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation<
    RevenueEventRow,
    Error,
    { amount_minor: number; kind?: string; reference?: string }
  >({
    mutationFn: (body) =>
      apiFetch<RevenueEventRow>(`/api/v1/deals/${dealId}/revenue`, {
        method: "POST",
        body,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: REVENUE_QUERY_KEY });
    },
  });
}

export function useDealChain(id: string | undefined) {
  return useQuery({
    queryKey: [...REVENUE_QUERY_KEY, id, "chain"],
    queryFn: () => apiFetch<DealChain>(`/api/v1/deals/${id}/chain`),
    enabled: Boolean(id),
  });
}

export function useChurnCustomer() {
  const queryClient = useQueryClient();
  return useMutation<Customer, Error, { id: string; reason: string }>({
    mutationFn: ({ id, reason }) =>
      apiFetch<Customer>(`/api/v1/customers/${id}/churn`, {
        method: "POST",
        body: { reason },
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: REVENUE_QUERY_KEY });
    },
  });
}
