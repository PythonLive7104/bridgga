"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";

export interface AppNotification {
  id: string;
  kind: string;
  title: string;
  body: string;
  link: string;
  read: boolean;
  created_at: string;
}

export interface NotificationPreference {
  kind: string;
  label: string;
  in_app: boolean;
  email: boolean;
}

const KEY = ["notifications"] as const;
const PREFS_KEY = ["notification-preferences"] as const;

export function useNotifications() {
  const result = useQuery({
    queryKey: KEY,
    queryFn: () =>
      apiFetch<{ unread: number; results: AppNotification[] }>("/api/v1/notifications"),
    // A bell that only updates on reload is a bell nobody trusts. A minute is
    // frequent enough to feel live and cheap enough not to matter.
    refetchInterval: 60_000,
  });
  return {
    ...result,
    unread: result.data?.unread ?? 0,
    notifications: result.data?.results ?? [],
  };
}

export function useMarkRead() {
  const queryClient = useQueryClient();
  return useMutation<unknown, Error, string | "all">({
    mutationFn: (id) =>
      apiFetch(
        id === "all"
          ? "/api/v1/notifications/read-all"
          : `/api/v1/notifications/${id}/read`,
        { method: "POST" },
      ),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: KEY }),
  });
}

// One shared empty list: a new one on every render restarts the screen's effect
// again and again while the preferences load.
const NONE: NotificationPreference[] = [];

export function useNotificationPreferences() {
  const result = useQuery({
    queryKey: PREFS_KEY,
    queryFn: () =>
      apiFetch<{ preferences: NotificationPreference[] }>(
        "/api/v1/notifications/preferences",
      ),
  });
  return { ...result, preferences: result.data?.preferences ?? NONE };
}

export function useSavePreferences() {
  const queryClient = useQueryClient();
  return useMutation<unknown, Error, NotificationPreference[]>({
    mutationFn: (preferences) =>
      apiFetch("/api/v1/notifications/preferences", {
        method: "PUT",
        body: {
          preferences: preferences.map(({ kind, in_app, email }) => ({
            kind,
            in_app,
            email,
          })),
        },
      }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: PREFS_KEY }),
  });
}
