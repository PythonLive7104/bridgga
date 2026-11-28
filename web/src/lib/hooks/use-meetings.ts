"use client";

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { apiFetch, type Paginated } from "@/lib/api/client";
import type {
  AvailabilityResult,
  BookingLink,
  CalendarCapability,
  CalendarConnection,
  Meeting,
  MeetingReminder,
  MeetingStatusName,
  PublicBooking,
} from "@/lib/api/types";

export const MEETINGS_QUERY_KEY = ["meetings"] as const;

export function useMeetings(filters: { mine?: boolean; needsOutcome?: boolean } = {}) {
  const result = useQuery({
    queryKey: [...MEETINGS_QUERY_KEY, "list", filters],
    queryFn: () =>
      apiFetch<Paginated<Meeting> & { count: number }>("/api/v1/meetings", {
        searchParams: {
          ...(filters.mine ? { mine: "true" } : {}),
          ...(filters.needsOutcome ? { needs_outcome: "true" } : {}),
        },
      }),
    placeholderData: keepPreviousData,
  });

  return {
    ...result,
    meetings: result.data?.results ?? [],
    total: result.data?.count ?? 0,
  };
}

export function useBookingLinks() {
  const result = useQuery({
    queryKey: [...MEETINGS_QUERY_KEY, "links"],
    queryFn: () =>
      apiFetch<Paginated<BookingLink> & { count: number }>("/api/v1/meetings/links"),
  });
  return { ...result, links: result.data?.results ?? [] };
}

/**
 * The organiser's own view of a link's availability.
 *
 * Returns `unverified_because` as well as the slots, which the public page
 * deliberately does not: "their calendar sync is broken" is the organiser's
 * business, not a stranger's.
 */
export function useLinkAvailability(id: string | undefined) {
  return useQuery({
    queryKey: [...MEETINGS_QUERY_KEY, "availability", id],
    queryFn: () =>
      apiFetch<AvailabilityResult>(`/api/v1/meetings/links/${id}/availability`),
    enabled: Boolean(id),
  });
}

/**
 * Every provider section 45 names, and whether it can be used.
 *
 * Read from the server rather than hardcoded, so an integration that is
 * blocked says what is missing instead of failing when somebody clicks it.
 */
export function useCalendarProviders() {
  return useQuery({
    queryKey: [...MEETINGS_QUERY_KEY, "providers"],
    queryFn: () =>
      apiFetch<{ providers: CalendarCapability[] }>(
        "/api/v1/meetings/calendars/providers",
      ),
  });
}

export function useCalendarConnections() {
  const result = useQuery({
    queryKey: [...MEETINGS_QUERY_KEY, "calendars"],
    queryFn: () =>
      apiFetch<Paginated<CalendarConnection> & { count: number }>(
        "/api/v1/meetings/calendars",
      ),
  });
  return { ...result, connections: result.data?.results ?? [] };
}

/**
 * Say what happened.
 *
 * Its own endpoint rather than a PATCH on `status`: a clock never writes
 * `held`, and neither does a field update. This stamps who said so.
 */
export function useSetOutcome() {
  const queryClient = useQueryClient();
  return useMutation<
    Meeting,
    Error,
    { id: string; status: MeetingStatusName; note?: string }
  >({
    mutationFn: ({ id, status, note }) =>
      apiFetch<Meeting>(`/api/v1/meetings/${id}/outcome`, {
        method: "POST",
        body: { status, note: note ?? "" },
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: MEETINGS_QUERY_KEY });
    },
  });
}

export function useCancelMeeting() {
  const queryClient = useQueryClient();
  return useMutation<Meeting, Error, { id: string; reason?: string }>({
    mutationFn: ({ id, reason }) =>
      apiFetch<Meeting>(`/api/v1/meetings/${id}/cancel`, {
        method: "POST",
        body: { reason: reason ?? "" },
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: MEETINGS_QUERY_KEY });
    },
  });
}

export function useMeetingReminders(id: string | undefined) {
  return useQuery({
    queryKey: [...MEETINGS_QUERY_KEY, id, "reminders"],
    queryFn: () => apiFetch<MeetingReminder[]>(`/api/v1/meetings/${id}/reminders`),
    enabled: Boolean(id),
  });
}

// --------------------------------------------------------------------------
// The public booking page
// --------------------------------------------------------------------------
//
// No organization header and no session: the whole point is a link somebody
// who has never heard of this product can open.

export function usePublicBooking(slug: string) {
  return useQuery({
    queryKey: ["public-booking", slug],
    queryFn: () => apiFetch<PublicBooking>(`/api/v1/meetings/book/${slug}`),
    retry: false,
  });
}

export function useBookSlot(slug: string) {
  return useMutation<
    { booked: boolean; starts_at: string; timezone: string; location: string },
    Error,
    { starts_at: string; email: string; name: string; note: string; timezone: string }
  >({
    mutationFn: (body) =>
      apiFetch(`/api/v1/meetings/book/${slug}`, { method: "POST", body }),
  });
}
