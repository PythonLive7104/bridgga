"use client";

import { Bot, Check, Copy, Sparkles, Tag, TriangleAlert, User } from "lucide-react";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import type {
  Conversation,
  ConversationState,
  NextAction,
  ReplyCategory,
  ThreadEntry,
} from "@/lib/api/types";
import {
  useClassifyThread,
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
 *
 * **A label narrows the list and decides nothing.** Section 42's twelve
 * categories are what makes an inbox of two hundred threads usable, so they
 * are a filter and a badge. Nothing on this screen acts on one, because
 * nothing in the backend does either: a reply is suppressed, a sequence is
 * stopped and a lead is moved on facts that arrived with the email, before
 * any model ran. See docs/adr/0020.
 *
 * **Where there is room, the reasoning is text rather than a tooltip.** A
 * category on its own is an assertion and section 8.9 wants what it rests on
 * beside it -- but a `title` attribute is not available to a keyboard or a
 * screen reader, so in the thread, where there is space, the model's reason
 * is a visible line (section 112). The compact list row shows the label
 * alone, and clicking the row is how you get the reason.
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

/**
 * Wording the twelve labels in the terms a salesperson uses, not the enum's.
 * `wrong_person` is "Not their area" because that is what the reply said;
 * `unclear` is "Could not tell", which is an admission rather than a verdict.
 */
const CATEGORY_LABEL: Record<ReplyCategory, string> = {
  interested: "Interested",
  meeting_request: "Wants to meet",
  question: "Asked a question",
  objection: "Raised an objection",
  not_interested: "Not interested",
  unsubscribe: "Asked to be removed",
  wrong_person: "Not their area",
  out_of_office: "Out of office",
  referral: "Referred someone",
  spam: "Spam",
  angry: "Angry",
  unclear: "Could not tell",
};

/**
 * Colour carries urgency, not sentiment. `unsubscribe` is not "bad news" --
 * it is already handled, so it reads as neutral; `angry` is hot because it
 * is the one that needs somebody today.
 */
const CATEGORY_TONE: Record<
  ReplyCategory,
  "hot" | "warm" | "cold" | "neutral" | "accent"
> = {
  interested: "accent",
  meeting_request: "accent",
  question: "warm",
  objection: "warm",
  not_interested: "cold",
  unsubscribe: "neutral",
  wrong_person: "neutral",
  out_of_office: "neutral",
  referral: "warm",
  spam: "cold",
  angry: "hot",
  unclear: "neutral",
};

/**
 * The labels worth a filter chip, in the order somebody works through an
 * inbox: the ones that can turn into revenue, then the one that needs an
 * apology. `out_of_office` and `spam` are deliberately absent -- they are
 * reachable by the dropdown and do not deserve a permanent button.
 */
const CATEGORY_FILTERS: ReplyCategory[] = [
  "meeting_request",
  "interested",
  "question",
  "objection",
  "referral",
  "angry",
];

const FILTERS: Array<{ label: string; value: ConversationState | undefined }> = [
  { label: "Needs a response", value: "needs_response" },
  { label: "Waiting", value: "awaiting_reply" },
  { label: "All", value: undefined },
];

/**
 * Section 42's label.
 *
 * A low-confidence label says so on its face: a category presented with the
 * same certainty whether the model was sure or guessing is exactly what
 * section 8.9 forbids. The word is always present as well as the colour, so
 * the badge reads correctly in monochrome (section 112).
 */
function CategoryBadge({
  category,
  confidence,
  className,
}: {
  category: ReplyCategory | "";
  confidence?: string;
  className?: string;
}) {
  if (!category) return null;
  const unsure = confidence === "low";
  return (
    <Badge tone={CATEGORY_TONE[category]} className={className}>
      <Tag className="size-3" aria-hidden />
      {CATEGORY_LABEL[category]}
      {unsure ? <span className="opacity-70"> · unsure</span> : null}
    </Badge>
  );
}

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
        {/* Inbound only. The backend leaves it blank on everything we sent,
            and a label on our own message would be marking our own homework. */}
        <CategoryBadge category={entry.category} confidence={entry.category_confidence} />
      </div>
      <p className="whitespace-pre-wrap text-sm text-fg">{entry.text}</p>
      {entry.category_reasoning ? (
        // Visible, not a tooltip: a label is an assertion and the reason is
        // what makes it checkable, so it has to be readable by everybody.
        <p className="mt-2 border-t border-border pt-2 text-xs text-fg-subtle">
          Read as &ldquo;{CATEGORY_LABEL[entry.category as ReplyCategory]}&rdquo; because{" "}
          {entry.category_reasoning.charAt(0).toLowerCase() +
            entry.category_reasoning.slice(1)}
        </p>
      ) : null}
    </li>
  );
}

function Brief({ id }: { id: string }) {
  const thread = useConversationThread(id);
  const write = useWriteBrief(id);
  const close = useCloseConversation(id);
  const classify = useClassifyThread(id);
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
  const labelled = Boolean(conversation.latest_category);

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
          <div className="flex shrink-0 items-center gap-2">
            <CategoryBadge category={conversation.latest_category} />
            <Badge tone={STATE_TONE[conversation.state]}>
              {STATE_LABEL[conversation.state]}
            </Badge>
          </div>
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
          {/* Section 43's CRM stage, which section 44's pipeline supplies.
              Until 4.2 this said "not built yet" and named the phase, because
              a stage derived from a lead status would have been a different
              thing wearing the same label. "Not in the pipeline" is a state
              somebody can act on and reads differently. */}
          <div className="flex gap-1.5">
            <dt>Pipeline stage</dt>
            <dd className="text-fg-muted">
              {data.crm.in_pipeline ? (
                <>
                  {data.crm.stage}
                  {data.crm.is_qualified ? (
                    <span className="text-accent"> · qualified</span>
                  ) : null}
                </>
              ) : (
                "not in the pipeline"
              )}
            </dd>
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

      <div className="flex flex-wrap items-center gap-3">
        {conversation.state !== "closed" ? (
          <Button
            variant="ghost"
            loading={close.isPending}
            onClick={() => close.mutate()}
          >
            Close this thread
          </Button>
        ) : null}
        {/* Here for the thread that arrived while the provider was down, and
            for disagreeing with a label. It re-reads the replies and changes
            nothing else about the campaign. */}
        <Button
          variant="ghost"
          loading={classify.isPending}
          onClick={() => classify.mutate(labelled)}
        >
          <Tag className="size-4" aria-hidden />
          {labelled ? "Read the replies again" : "Label the replies"}
        </Button>
      </div>

      {classify.data?.suppressed.length ? (
        <p className="flex items-start gap-2 rounded-lg border border-border bg-bg-subtle p-2.5 text-xs text-fg-subtle">
          <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          {/* A suppression a model decided on is something an operator must
              be able to see happening. */}
          Added to your suppression list, because the reply asked to stop in wording the
          keyword check does not match: {classify.data.suppressed.join(", ")}.
        </p>
      ) : null}

      {/* A partial failure returns 200 with the reasons in `problems`, and
          silence after a button press is how somebody concludes the button
          is broken. */}
      {classify.data?.problems.length ? (
        <p className="flex items-start gap-2 rounded-lg border border-border bg-bg-subtle p-2.5 text-xs text-fg-subtle">
          <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          <span>
            Some replies could not be read: {classify.data.problems.join(" ")} The thread
            itself is unaffected.
          </span>
        </p>
      ) : classify.isError ? (
        <p className="text-xs text-negative">
          Nothing could be labelled. The thread itself is unaffected.
        </p>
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
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <CategoryBadge
            category={conversation.latest_category}
            confidence={latest?.category_confidence}
          />
          {conversation.state === "needs_response" ? (
            <Badge tone="hot">Needs a response</Badge>
          ) : null}
          {/* Not yet labelled and not yet attempted are different from
              labelled-and-failed, and only the second is worth a word on a
              list row: the first resolves itself in seconds. */}
          {!conversation.latest_category && latest?.classification_attempted ? (
            <span className="text-xs text-fg-subtle">label unavailable</span>
          ) : null}
        </div>
      </button>
    </li>
  );
}

export default function InboxPage() {
  const [filter, setFilter] = React.useState<ConversationState | undefined>(
    "needs_response",
  );
  const [category, setCategory] = React.useState<ReplyCategory | undefined>();
  const [selected, setSelected] = React.useState<string>();
  // Arriving from the AI Sales Agent page with ?thread=<id> opens that thread.
  // Read once on the client rather than through useSearchParams, which would
  // force a Suspense boundary around the whole page.
  React.useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("thread");
    if (id) setSelected(id);
  }, []);
  const { conversations, total, isLoading } = useConversations(filter, category);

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

      <div className="mb-3 flex flex-wrap gap-2">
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

      {/* Section 42, which is what makes two hundred threads workable. The
          chips narrow the list; they never act on anything. */}
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <span className="text-xs text-fg-subtle">What they said</span>
        <button
          type="button"
          onClick={() => setCategory(undefined)}
          className={cn(
            "rounded-full border px-3 py-1 text-xs transition",
            category === undefined
              ? "border-accent bg-accent-subtle text-accent"
              : "border-border text-fg-muted hover:border-border-strong",
          )}
        >
          Anything
        </button>
        {CATEGORY_FILTERS.map((option) => (
          <button
            key={option}
            type="button"
            onClick={() => setCategory(option === category ? undefined : option)}
            className={cn(
              "rounded-full border px-3 py-1 text-xs transition",
              category === option
                ? "border-accent bg-accent-subtle text-accent"
                : "border-border text-fg-muted hover:border-border-strong",
            )}
          >
            {CATEGORY_LABEL[option]}
          </button>
        ))}
      </div>

      {isLoading ? (
        <div className="h-64 animate-pulse rounded-xl bg-bg-subtle" aria-busy />
      ) : total === 0 ? (
        // A filtered empty list is not an empty inbox, and telling somebody
        // "no replies yet" when they have narrowed to `angry` is how a
        // screen loses trust over something trivial.
        <EmptyState
          title={category ? "Nothing matches that" : "No replies yet"}
          description={
            category
              ? `No thread's latest reply was read as "${CATEGORY_LABEL[category]}". ` +
                "Clear the filter to see the rest."
              : "When somebody answers a campaign, the thread appears here with a " +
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
