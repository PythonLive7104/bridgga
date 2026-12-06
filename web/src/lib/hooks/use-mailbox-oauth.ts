"use client";

import { useMutation, useQuery } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";

/** Which of Gmail and Microsoft this deployment can sign in to. */
export function useMailboxOAuth() {
  return useQuery({
    queryKey: ["mailbox-oauth"],
    queryFn: () => apiFetch<Record<string, boolean>>("/api/v1/messaging/oauth"),
    staleTime: 60_000,
  });
}

/** Ask for the provider's sign-in URL, then send the browser there. */
export function useStartMailboxOAuth() {
  return useMutation<{ url: string }, Error, string>({
    mutationFn: (provider) =>
      apiFetch<{ url: string }>("/api/v1/messaging/oauth", {
        method: "POST",
        body: { provider },
      }),
    onSuccess: ({ url }) => {
      window.location.assign(url);
    },
  });
}
