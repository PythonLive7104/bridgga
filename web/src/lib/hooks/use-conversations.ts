"use client";

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { apiFetch, type Paginated } from "@/lib/api/client";
import type {
  Conversation,
  ConversationState,
  ConversationThread,
} from "@/lib/api/types";

export const CONVERSATIONS_QUERY_KEY = ["conversations"] as const;

export function useConversations(state?: ConversationState) {
  const result = useQuery({
    queryKey: [...CONVERSATIONS_QUERY_KEY, { state }],
    queryFn: () =>
      apiFetch<Paginated<Conversation> & { count: number }>("/api/v1/conversations", {
        searchParams: state ? { state } : undefined,
      }),
    placeholderData: keepPreviousData,
  });

  return {
    ...result,
    conversations: result.data?.results ?? [],
    total: result.data?.count ?? 0,
  };
}

/**
 * The thread and section 43's panel in one request.
 *
 * A GET, and deliberately cheap: it returns the *stored* brief and never
 * writes one, because a page view that spent money would bill somebody for
 * opening an inbox.
 */
export function useConversationThread(id: string | undefined) {
  return useQuery({
    queryKey: [...CONVERSATIONS_QUERY_KEY, id, "thread"],
    queryFn: () => apiFetch<ConversationThread>(`/api/v1/conversations/${id}/thread`),
    enabled: Boolean(id),
  });
}

/** Writes the summary, next action and draft. A POST, because it costs money. */
export function useWriteBrief(id: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation<unknown, Error, boolean>({
    mutationFn: (force: boolean) =>
      apiFetch(`/api/v1/conversations/${id}/brief`, {
        method: "POST",
        searchParams: force ? { force: "true" } : undefined,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_QUERY_KEY });
    },
  });
}

export function useCloseConversation(id: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<Conversation>(`/api/v1/conversations/${id}/close`, {
        method: "POST",
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_QUERY_KEY });
    },
  });
}
