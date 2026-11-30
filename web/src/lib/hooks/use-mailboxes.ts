"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch, type Paginated } from "@/lib/api/client";
import type { AIBudget, Mailbox } from "@/lib/api/types";

export const MAILBOX_QUERY_KEY = ["mailboxes"] as const;

export function useMailboxes() {
  const result = useQuery({
    queryKey: MAILBOX_QUERY_KEY,
    queryFn: () =>
      apiFetch<Paginated<Mailbox> & { count: number }>("/api/v1/messaging/mailboxes"),
  });
  return {
    ...result,
    mailboxes: result.data?.results ?? [],
    total: result.data?.count ?? 0,
  };
}

export interface ConnectMailbox {
  provider: string;
  email_address: string;
  display_name?: string;
  secret?: string;
  host?: string;
  port?: number;
  username?: string;
  timezone_name?: string;
}

export function useConnectMailbox() {
  const queryClient = useQueryClient();
  return useMutation<Mailbox, Error, ConnectMailbox>({
    mutationFn: (body) =>
      apiFetch<Mailbox>("/api/v1/messaging/mailboxes", { method: "POST", body }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: MAILBOX_QUERY_KEY });
    },
  });
}

/**
 * Prove the credential works.
 *
 * A mailbox is `connected` only once something proved it (3.2's rule), so
 * this is the step that moves it out of `pending` — not saving the form.
 */
export function useVerifyMailbox() {
  const queryClient = useQueryClient();
  return useMutation<Mailbox, Error, string>({
    mutationFn: (id) =>
      apiFetch<Mailbox>(`/api/v1/messaging/mailboxes/${id}/verify`, { method: "POST" }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: MAILBOX_QUERY_KEY });
    },
  });
}

/** Look up SPF, DKIM and DMARC for the sending domain. */
export function useCheckDomain() {
  const queryClient = useQueryClient();
  return useMutation<Mailbox, Error, string>({
    mutationFn: (id) =>
      apiFetch<Mailbox>(`/api/v1/messaging/mailboxes/${id}/check-domain`, {
        method: "POST",
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: MAILBOX_QUERY_KEY });
    },
  });
}

export function useUpdateMailbox(id: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation<Mailbox, Error, Partial<Mailbox> & { secret?: string }>({
    mutationFn: (body) =>
      apiFetch<Mailbox>(`/api/v1/messaging/mailboxes/${id}`, { method: "PATCH", body }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: MAILBOX_QUERY_KEY });
    },
  });
}

/**
 * The workspace's AI budget (Gate U).
 *
 * Shown beside the mailboxes because both are "what this workspace is
 * allowed to spend and send" — and because the cap can refuse somebody's
 * work, so it should not be hidden behind a billing page nobody opens.
 */
export function useAIBudget() {
  return useQuery({
    queryKey: ["ai-budget"],
    queryFn: () => apiFetch<AIBudget>("/api/v1/billing/ai-budget"),
  });
}

export function useSetAIBudget() {
  const queryClient = useQueryClient();
  return useMutation<AIBudget, Error, { cap_minor: number | null }>({
    mutationFn: (body) =>
      apiFetch<AIBudget>("/api/v1/billing/ai-budget", { method: "PATCH", body }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["ai-budget"] });
    },
  });
}
