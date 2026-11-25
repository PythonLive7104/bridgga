"use client";

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { apiFetch, type Paginated } from "@/lib/api/client";
import type {
  ClassifyResult,
  Conversation,
  ConversationState,
  ConversationThread,
  ReplyCategory,
} from "@/lib/api/types";

export const CONVERSATIONS_QUERY_KEY = ["conversations"] as const;

export function useConversations(state?: ConversationState, category?: ReplyCategory) {
  const result = useQuery({
    queryKey: [...CONVERSATIONS_QUERY_KEY, { state, category }],
    queryFn: () =>
      apiFetch<Paginated<Conversation> & { count: number }>("/api/v1/conversations", {
        searchParams: {
          ...(state ? { state } : {}),
          // Section 42's reason for existing. Filtered on the backend
          // rather than in the browser: the list is paginated, so filtering
          // the current page would quietly hide the matches on page two.
          ...(category ? { latest_category: category } : {}),
        },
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

/**
 * Labels the replies in a thread (section 42).
 *
 * Normally there is nothing to do: a reply is labelled on a worker within
 * seconds of arriving. This is for the two cases where that did not happen --
 * the provider was down, or somebody disagrees with the label and wants it
 * redone against the current prompt.
 *
 * A POST because it costs money, like the brief. It changes nothing about
 * the campaign: a label is stored, shown and sorted on, and what acts on a
 * reply happened when it arrived. See docs/adr/0020.
 */
export function useClassifyThread(id: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation<ClassifyResult, Error, boolean>({
    mutationFn: (force: boolean) =>
      apiFetch<ClassifyResult>(`/api/v1/conversations/${id}/classify`, {
        method: "POST",
        searchParams: force ? { force: "true" } : undefined,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_QUERY_KEY });
    },
  });
}
