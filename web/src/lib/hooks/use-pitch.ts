"use client";

import { useMutation } from "@tanstack/react-query";

import { ApiError, apiFetch } from "@/lib/api/client";

export interface Pitch {
  fit: "strong" | "partial" | "weak";
  fit_reason: string;
  subject: string;
  message: string;
  from_the_post: string[];
  proof_used: string[];
  questions: string[];
}

export interface PitchResult {
  pitch: Pitch;
  /** Why a drafted message was thrown away, if it was. */
  refused: string;
}

/** Draft a reply to a job post. A POST because it spends money. */
export function useDraftPitch() {
  return useMutation<PitchResult, Error, string>({
    mutationFn: (post) =>
      apiFetch<PitchResult>("/api/v1/freelancer/pitch", {
        method: "POST",
        body: { post },
      }),
  });
}

export function pitchErrorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.fieldErrors.post?.[0] ?? error.message;
  return error instanceof Error ? error.message : "Something went wrong.";
}
