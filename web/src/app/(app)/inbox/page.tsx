"use client";

import { Bot, Check, Copy, Sparkles, TriangleAlert, User } from "lucide-react";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import type {
  Conversation,
  ConversationState,
  NextAction,
  ThreadEntry,
} from "@/lib/api/types";
import {
  useCloseConversation,
  useConversationThread,
  useConversations,
  useWriteBrief,
} from "@/lib/hooks/use-conversations";
import { cn } from "@/lib/utils";

/**
 * The unified inbox (PRD section 43).
 *
 * Four decisions, each the opposite of what an AI inbox usually does.
 *
 * **The draft reply has a Copy button, not a Send button.** There is no send
 * endpoint behind this screen at all. Section 8.4 keeps a human in the loop,
 * and section 41 puts autonomous replying behind an approved knowledge base,
 * a communication policy and an audit trail -- Phase 7, not this. A Send
 * button here would be a promise the backend deliberately cannot keep.
 *
 * **The brief is written on request, not on arrival.** Each one is a paid
 * model call, so opening a thread shows whatever was already written and a
 * button writes a new one. An inbox that briefed everything it loaded would
 * bill somebody for scrolling.
 *
 * **What the agent refused to promise is shown next to what it wrote.** A
 * draft that withholds a price is only trustworthy if the salesperson can see
 * that the price was withheld on purpose, and what is therefore still open.
 *
 * **An automatic reply looks different from a person.** The whole point of
 * separating them in 3.8 was so a holiday does not read as interest, and
 * that distinction has to survive onto the screen.
 */

const STATE_LABEL: Record<ConversationState, string> = {
  awaiting_reply: "Waiting for them",
  needs_response: "Needs a response",
  responded: "Responded",
  closed: "Closed",
};

const STATE_TONE: Record<ConversationState, "hot" | "warm" | "cold" | "neutral"> = {
  awaiting_reply: "neutral",
  needs_response: "hot",
  responded: "cold",
  closed: "cold",
};

const ACTION_LABEL: Record<NextAction, string> = {
  reply: "Reply",
  answer_question: "Answer their question",
  propose_time: "Propose a time",
  reroute: "Pass it on",
  wait: "Wait",
  close: "Close it",
  needs_a_human: "Read this one yourself",
};

const FILTERS: Array<{ label: string; value: ConversationState | undefined }> = [
  { label: "Needs a response", value: "needs_response" },
  { label: "Waiting", value: "awaiting_reply" },
  { label: "All", value: undefined },
];

function when(value: string | null): string {
  if (!value) return "";
  return new Date(value).toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function ThreadBubble({ entry }: { entry: ThreadEntry }) {
  const outbound = entry.direction === "out";
  return (
    <li
      className={cn(
        "rounded-lg border p-3",
        outbound ? "border-border bg-bg-subtle" : "border-accent/30 bg-accent-subtle",
      )}
    >
      <div className="mb-1.5 flex flex-wrap items-center gap-2 text-xs text-fg-subtle">
        {outbound ? (
          <span>You sent</span>
        ) : entry.is_human ? (
          <span className="flex items-center gap-1 text-fg-muted">
            <User className="size-3" aria-hidden />
            They replied
          </span>
        ) : (
          // The 3.8 distinction, carried onto the screen: a holiday must not
          // read as interest.
          <span className="flex items-center gap-1">
            <Bot className="size-3" aria-hidden />
            Automatic reply
            {entry.auto_reply_kind
              ? ` (${entry.auto_reply_kind.replace(/_/g, " ")})`
              : null}
          </span>
        )}
        <span>·</span>
        <span>{when(entry.at)}</span>
        {outbound && entry.personalized ? (
          <>
            <span>·</span>
            <span>written for them</span>
          </>
        ) : null}
      </div>
      <p className="whitespace-pre-wrap text-sm text-fg">{entry.text}</p>
    </li>
  );
}

function Brief({ id }: { id: string }) {
  const thread = useConversationThread(id);
  const write = useWriteBrief(id);
  const close = useCloseConversation(id);
  const [copied, setCopied] = React.useState(false);

  const data = thread.data;
  const brief = data?.brief;

  async function copyDraft() {
    if (!brief?.draft_reply) return;
    try {
      await navigator.clipboard.writeText(brief.draft_reply);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  if (thread.isLoading) {
    return (
      <div className="space-y-3" aria-busy>
        <div className="h-24 animate-pulse rounded-xl bg-bg-subtle" />
        <div className="h-48 animate-pulse rounded-xl bg-bg-subtle" />
      </div>
    );
  }

  if (thread.isError || !data) {
    return <p className="text-sm text-negative">This thread could not be loaded.</p>;
  }

  const conversation = data.conversation;

  return (
    <div className="space-y-4">
      <header>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <h2 className="truncate text-lg font-semibold text-fg">
              {conversation.person_name || conversation.person_email}
            </h2>
            <p className="mt-0.5 text-sm text-fg-subtle">
              {conversation.company_name ? `${conversation.company_name} · ` : ""}
              {conversation.person_email}
            </p>
          </div>
          <Badge tone={STATE_TONE[conversation.state]}>
            {STATE_LABEL[conversation.state]}
          </Badge>
        </div>

        <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-xs text-fg-subtle">
          {data.crm.opportunity_score !== null ? (
            <div className="flex gap-1.5">
              <dt>Score</dt>
              <dd className="tabular text-fg-muted">
                {data.crm.opportunity_score}
                {data.crm.score_confidence !== null
                  ? ` · ${data.crm.score_confidence}% confidence`
                  : ""}
              </dd>
            </div>
          ) : null}
          {data.crm.lead_status ? (
            <div className="flex gap-1.5">
              <dt>Lead</dt>
              <dd className="text-fg-muted">{data.crm.lead_status}</dd>
            </div>
          ) : null}
          {/* Section 43 asks for a CRM stage. Saying it is not built yet is
              the honest answer; a stage derived from a lead status would be a
              different thing wearing the same label. */}
          <div className="flex gap-1.5">
            <dt>Pipeline stage</dt>
            <dd>not built yet — {data.crm.stage_source}</dd>
          </div>
          {conversation.campaign_name ? (
            <div className="flex gap-1.5">
              <dt>Campaign</dt>
              <dd className="text-fg-muted">{conversation.campaign_name}</dd>
            </div>
          ) : null}
        </dl>
      </header>

      <Card>
        <CardHeader className="flex-row items-center justify-between">
          <CardTitle>What to do about this</CardTitle>
          <Button
            variant="secondary"
            size="sm"
            loading={write.isPending}
            onClick={() => write.mutate(Boolean(brief))}
          >
            <Sparkles className="size-4" aria-hidden />
            {brief ? "Write it again" : "Write a brief"}
          </Button>
        </CardHeader>
        <CardContent className="pt-0">
          {!brief ? (
            <p className="text-sm text-fg-subtle">
              Nothing written yet. Each brief is a paid model call, so it happens when you
              ask rather than when the page loads.
            </p>
          ) : (
            <div className="space-y-3">
              {!data.brief_is_current ? (
                <p className="flex items-start gap-2 rounded-lg border border-border bg-bg-subtle p-2.5 text-xs text-fg-subtle">
                  <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />A
                  newer reply has arrived since this was written.
                </p>
              ) : null}

              <p className="text-sm text-fg">{brief.summary}</p>

              <div className="flex flex-wrap items-center gap-2">
                <Badge tone="accent">{ACTION_LABEL[brief.next_action]}</Badge>
                {brief.sentiment ? <Badge tone="neutral">{brief.sentiment}</Badge> : null}
                <span className="text-xs text-fg-subtle">
                  {brief.confidence} confidence
                </span>
              </div>
              {brief.why ? <p className="text-sm text-fg-subtle">{brief.why}</p> : null}

              {brief.draft_reply ? (
                <div className="rounded-lg border border-border bg-bg-subtle p-3">
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <p className="text-xs font-medium text-fg-muted">
                      Suggested reply — read it before you send it
                    </p>
                    {/* Copy, not send. There is no send endpoint behind this
                        screen, and a Send button would be a promise the
                        backend deliberately cannot keep. */}
                    <Button variant="ghost" size="sm" onClick={() => void copyDraft()}>
                      {copied ? (
                        <Check className="size-3.5" aria-hidden />
                      ) : (
                        <Copy className="size-3.5" aria-hidden />
                      )}
                      {copied ? "Copied" : "Copy"}
                    </Button>
                  </div>
                  <p className="whitespace-pre-wrap text-sm text-fg">
                    {brief.draft_reply}
                  </p>
                </div>
              ) : data.draft_refused ? (
                <p className="flex items-start gap-2 rounded-lg border border-negative/40 bg-negative/8 p-3 text-sm text-fg">
                  <TriangleAlert
                    className="mt-0.5 size-4 shrink-0 text-negative"
                    aria-hidden
                  />
                  <span>No draft: {data.draft_refused}</span>
                </p>
              ) : (
                <p className="text-sm text-fg-subtle">
                  No draft — this one is better answered by hand.
                </p>
              )}

              {brief.commitments_avoided.length > 0 ? (
                <div>
                  <p className="mb-1 text-xs font-medium text-fg-muted">
                    Deliberately not promised
                  </p>
                  <ul className="list-inside list-disc space-y-0.5 text-sm text-fg-subtle">
                    {brief.commitments_avoided.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {brief.unknowns.length > 0 ? (
                <div>
                  <p className="mb-1 text-xs font-medium text-fg-muted">Still unknown</p>
                  <ul className="list-inside list-disc space-y-0.5 text-sm text-fg-subtle">
                    {brief.unknowns.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>The conversation</CardTitle>
        </CardHeader>
        <CardContent className="pt-0">
          <ul className="space-y-3">
            {data.thread.map((entry, index) => (
              <ThreadBubble
                key={`${entry.direction}-${entry.at}-${index}`}
                entry={entry}
              />
            ))}
          </ul>
        </CardContent>
      </Card>

      {conversation.state !== "closed" ? (
        <Button variant="ghost" loading={close.isPending} onClick={() => close.mutate()}>
          Close this thread
        </Button>
      ) : null}
    </div>
  );
}

function Row({
  conversation,
  selected,
  onSelect,
}: {
  conversation: Conversation;
  selected: boolean;
  onSelect: () => void;
}) {
  const latest = conversation.latest;
  return (
    <li>
      <button
        type="button"
        onClick={onSelect}
        className={cn(
          "w-full rounded-lg border p-3 text-left transition",
          selected
            ? "border-accent bg-accent-subtle"
            : "border-border bg-surface hover:border-border-strong",
        )}
      >
        <div className="flex items-start justify-between gap-2">
          <p className="min-w-0 truncate text-sm font-medium text-fg">
            {conversation.person_name || conversation.person_email}
          </p>
          <span className="shrink-0 text-xs text-fg-subtle">
            {when(conversation.last_inbound_at)}
          </span>
        </div>
        <p className="mt-0.5 truncate text-xs text-fg-subtle">
          {conversation.company_name || conversation.subject}
        </p>
        {latest ? (
          <p className="mt-1.5 line-clamp-2 text-sm text-fg-muted">
            {!latest.is_human ? (
              <span className="mr-1 inline-flex items-center gap-1 text-fg-subtle">
                <Bot className="inline size-3" aria-hidden />
              </span>
            ) : null}
            {latest.preview}
          </p>
        ) : null}
        {conversation.state === "needs_response" ? (
          <Badge tone="hot" className="mt-2">
            Needs a response
          </Badge>
        ) : null}
      </button>
    </li>
  );
}

export default function InboxPage() {
  const [filter, setFilter] = React.useState<ConversationState | undefined>(
    "needs_response",
  );
  const [selected, setSelected] = React.useState<string>();
  const { conversations, total, isLoading } = useConversations(filter);

  const active = selected ?? conversations[0]?.id;

  return (
    <div className="mx-auto w-full max-w-6xl px-4 py-8">
      <header className="mb-5">
        <h1 className="text-2xl font-semibold tracking-tight text-fg">Inbox</h1>
        <p className="mt-1 text-sm text-fg-subtle">
          Replies to your campaigns. Automatic replies are marked, so a holiday does not
          read as interest.
        </p>
      </header>

      <div className="mb-4 flex flex-wrap gap-2">
        {FILTERS.map((option) => (
          <button
            key={option.label}
            type="button"
            onClick={() => setFilter(option.value)}
            className={cn(
              "rounded-full border px-3 py-1 text-sm transition",
              filter === option.value
                ? "border-accent bg-accent-subtle text-accent"
                : "border-border text-fg-muted hover:border-border-strong",
            )}
          >
            {option.label}
          </button>
        ))}
      </div>

      {isLoading ? (
        <div className="h-64 animate-pulse rounded-xl bg-bg-subtle" aria-busy />
      ) : total === 0 ? (
        <EmptyState
          title="No replies yet"
          description={
            "When somebody answers a campaign, the thread appears here with a " +
            "summary and a suggested reply you can edit before sending."
          }
        />
      ) : (
        <div className="grid gap-5 lg:grid-cols-[22rem_1fr]">
          <ul className="space-y-2">
            {conversations.map((conversation) => (
              <Row
                key={conversation.id}
                conversation={conversation}
                selected={conversation.id === active}
                onSelect={() => setSelected(conversation.id)}
              />
            ))}
          </ul>
          <div>{active ? <Brief id={active} /> : null}</div>
        </div>
      )}
    </div>
  );
}
