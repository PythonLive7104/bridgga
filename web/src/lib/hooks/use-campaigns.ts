"use client";

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { apiFetch, type Paginated } from "@/lib/api/client";
import type {
  ApprovalMode,
  Campaign,
  CampaignEnrollment,
  CampaignMessage,
  PersonalizeMode,
  PreLaunchPanel,
  Prospect,
} from "@/lib/api/types";

export const CAMPAIGNS_QUERY_KEY = ["campaigns"] as const;

export function useCampaigns(status?: string) {
  const result = useQuery({
    queryKey: [...CAMPAIGNS_QUERY_KEY, { status }],
    queryFn: () =>
      apiFetch<Paginated<Campaign> & { count: number }>("/api/v1/campaigns", {
        searchParams: status ? { status } : undefined,
      }),
    placeholderData: keepPreviousData,
  });

  return {
    ...result,
    campaigns: result.data?.results ?? [],
    total: result.data?.count ?? 0,
  };
}

export function useCampaign(id: string | undefined) {
  return useQuery({
    queryKey: [...CAMPAIGNS_QUERY_KEY, id],
    queryFn: () => apiFetch<Campaign>(`/api/v1/campaigns/${id}`),
    enabled: Boolean(id),
  });
}

/**
 * The pre-launch panel (PRD section 36).
 *
 * `withSamples` is false by default and the screen opts in once. Each sample
 * is a paid model call, so a panel that refetched them on every window focus
 * would quietly bill the customer for looking at the page.
 */
export function usePreLaunch(id: string | undefined, withSamples = false) {
  return useQuery({
    queryKey: [...CAMPAIGNS_QUERY_KEY, id, "pre-launch", withSamples],
    queryFn: () =>
      apiFetch<PreLaunchPanel>(`/api/v1/campaigns/${id}/pre-launch`, {
        searchParams: { samples: withSamples ? "true" : "false" },
      }),
    enabled: Boolean(id),
    refetchOnWindowFocus: false,
    staleTime: withSamples ? Infinity : 30_000,
  });
}

export function useCampaignEnrollments(id: string | undefined) {
  const result = useQuery({
    queryKey: [...CAMPAIGNS_QUERY_KEY, id, "enrollments"],
    queryFn: () =>
      apiFetch<Paginated<CampaignEnrollment> & { count: number }>(
        `/api/v1/campaigns/${id}/enrollments`,
      ),
    enabled: Boolean(id),
  });
  return {
    ...result,
    enrollments: result.data?.results ?? [],
    total: result.data?.count ?? 0,
  };
}

export function useCampaignMessages(id: string | undefined) {
  const result = useQuery({
    queryKey: [...CAMPAIGNS_QUERY_KEY, id, "messages"],
    queryFn: () =>
      apiFetch<Paginated<CampaignMessage> & { count: number }>(
        `/api/v1/campaigns/${id}/messages`,
      ),
    enabled: Boolean(id),
  });
  return {
    ...result,
    messages: result.data?.results ?? [],
    total: result.data?.count ?? 0,
  };
}

function useCampaignAction(id: string | undefined, path: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (reason?: string) =>
      apiFetch<Campaign>(`/api/v1/campaigns/${id}/${path}`, {
        method: "POST",
        body: reason ? { reason } : undefined,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: CAMPAIGNS_QUERY_KEY });
    },
  });
}

/** Starting a campaign is a deliberate act by a person (PRD section 8.4). */
export function useLaunchCampaign(id: string | undefined) {
  return useCampaignAction(id, "launch");
}

export function usePauseCampaign(id: string | undefined) {
  return useCampaignAction(id, "pause");
}

export function useStopCampaign(id: string | undefined) {
  return useCampaignAction(id, "stop");
}

export function useApproveMessage() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (messageId: string) =>
      apiFetch<CampaignMessage>(`/api/v1/campaign-messages/${messageId}/approve`, {
        method: "POST",
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: CAMPAIGNS_QUERY_KEY });
    },
  });
}

// --------------------------------------------------------------------------
// Creating a campaign
// --------------------------------------------------------------------------

export interface DraftStep {
  subject: string;
  body: string;
  delay_days: number;
}

export interface NewCampaign {
  name: string;
  mailboxId: string;
  approvalMode: ApprovalMode;
  personalizeMode: PersonalizeMode;
  steps: DraftStep[];
  personIds: string[];
}

export interface EnrollReport {
  enrolled: number;
  suppressed: string[];
  duplicates: string[];
  unusable: string[];
}

/** Nobody chosen could be written to; the message says why for each. */
export class NobodyEnrolled extends Error {
  constructor(readonly reasons: string[]) {
    super(reasons.join(" "));
  }
}

/**
 * A campaign, its messages and its audience, saved as a draft.
 *
 * Three calls, and a draft with no messages or nobody in it is a dead end with
 * no screen to finish it on. So a failure part way removes what was made.
 */
export function useCreateCampaign() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: NewCampaign) => {
      const campaign = await apiFetch<Campaign>("/api/v1/campaigns", {
        method: "POST",
        body: {
          name: input.name,
          channel: "email",
          mailbox_ids: [input.mailboxId],
          approval_mode: input.approvalMode,
          personalize_mode: input.personalizeMode,
        },
      });
      const base = `/api/v1/campaigns/${campaign.id}`;
      try {
        for (const step of input.steps) {
          await apiFetch(`${base}/steps`, { method: "POST", body: step });
        }
        const report = await apiFetch<EnrollReport>(`${base}/enroll`, {
          method: "POST",
          body: { person_ids: input.personIds },
        });
        if (report.enrolled === 0) {
          throw new NobodyEnrolled([...report.suppressed, ...report.unusable]);
        }
        return { campaign, report };
      } catch (error) {
        await apiFetch(base, { method: "DELETE" }).catch(() => undefined);
        throw error;
      }
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: CAMPAIGNS_QUERY_KEY });
    },
  });
}

export interface CampaignDraft {
  plan: {
    name: string;
    sequence: Array<DraftStep & { position: number }>;
  } | null;
  usable: boolean;
  problems: string[];
}

/** Messages written by AI from a sentence. Creates nothing. Uses credits. */
export function useDraftCampaign() {
  return useMutation({
    mutationFn: (brief: string) =>
      apiFetch<CampaignDraft>("/api/v1/campaigns/plan", {
        method: "POST",
        body: { brief },
      }),
  });
}

/** Messages written and waiting for a person to read them. */
export function useMessagesToApprove(campaignId: string | undefined) {
  const result = useQuery({
    queryKey: [...CAMPAIGNS_QUERY_KEY, campaignId, "to-approve"],
    queryFn: () =>
      apiFetch<Paginated<CampaignMessage>>("/api/v1/campaign-messages", {
        searchParams: {
          campaign__public_id: campaignId ?? "",
          status: "awaiting_approval",
          page_size: "200",
        },
      }),
    enabled: Boolean(campaignId),
  });
  return { ...result, messages: result.data?.results ?? [] };
}

/** Everyone in the workspace who has an address that can be written to. */
export function useContactablePeople() {
  const result = useQuery({
    queryKey: ["prospects", "contactable-people"],
    queryFn: () =>
      apiFetch<Paginated<Prospect>>("/api/v1/prospects", {
        searchParams: { contactable: "true", page_size: "200" },
      }),
  });
  const people = (result.data?.results ?? []).flatMap((prospect) =>
    prospect.contact?.contactable
      ? [{ ...prospect.contact, company: prospect.name }]
      : [],
  );
  return { ...result, people };
}
