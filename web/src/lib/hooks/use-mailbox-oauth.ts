"use client";

import { useMutation, useQuery } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";

export type OAuthPurpose = "mail" | "calendar";

/** Which providers this deployment can sign in to, for mail or for calendars. */
export function useMailboxOAuth(purpose: OAuthPurpose = "mail") {
  return useQuery({
    queryKey: ["mailbox-oauth", purpose],
    queryFn: () =>
      apiFetch<Record<string, boolean>>(`/api/v1/messaging/oauth?purpose=${purpose}`),
    staleTime: 60_000,
  });
}

/** Ask for the provider's sign-in URL, then send the browser there. */
export function useStartMailboxOAuth(purpose: OAuthPurpose = "mail") {
  return useMutation<{ url: string }, Error, string>({
    mutationFn: (provider) =>
      apiFetch<{ url: string }>("/api/v1/messaging/oauth", {
        method: "POST",
        body: { provider, purpose },
      }),
    onSuccess: ({ url }) => {
      window.location.assign(url);
    },
  });
}
