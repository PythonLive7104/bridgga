"use client";

import { Check, Copy } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { pitchErrorMessage, useDraftPitch } from "@/lib/hooks/use-pitch";
import { useSession } from "@/lib/hooks/use-session";

const FIT_WORDS = {
  strong: { label: "Good fit", tone: "positive" as const },
  partial: { label: "Partly a fit", tone: "warm" as const },
  weak: { label: "Not a fit", tone: "cold" as const },
};

/**
 * Reply to a job post (freelancer setup).
 *
 * Paste a post, get a draft written from your own services and results. There
 * is no Send button on purpose: you read it, change it and send it yourself.
 */
export default function PitchPage() {
  const { can } = useSession();
  const draft = useDraftPitch();
  const [post, setPost] = React.useState("");
  const [copied, setCopied] = React.useState(false);

  const result = draft.data;
  const text = result?.pitch.message
    ? `${result.pitch.subject ? `Subject: ${result.pitch.subject}\n\n` : ""}${result.pitch.message}`
    : "";

  const copy = async () => {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <header>
        <h1 className="text-xl font-semibold text-fg">Pitch a job</h1>
        <p className="text-sm text-fg-muted">
          Paste a job post or a request for help. You get a short reply written in your
          voice from your services and your own past results, and nothing else. You read
          it, change it and send it yourself.
        </p>
      </header>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          draft.mutate(post);
        }}
        className="space-y-3"
      >
        <label className="block space-y-1.5">
          <span className="text-sm font-medium text-fg">The post</span>
          <textarea
            value={post}
            onChange={(e) => setPost(e.target.value)}
            rows={9}
            maxLength={8000}
            disabled={!can("campaign.manage")}
            placeholder="Paste the whole post here."
            className="w-full rounded-[var(--radius-control)] border border-border bg-bg p-3 text-sm text-fg"
          />
        </label>
        <div className="flex flex-wrap items-center gap-3">
          <Button
            type="submit"
            loading={draft.isPending}
            disabled={post.trim().length < 40}
          >
            Write my pitch
          </Button>
          <span className="text-xs text-fg-muted">
            Uses credits. About half a minute.
          </span>
        </div>
        {draft.isError ? (
          <p role="alert" className="text-sm text-negative">
            {pitchErrorMessage(draft.error)}{" "}
            <Link href="/company-profile" className="underline">
              Your company
            </Link>
          </p>
        ) : null}
      </form>

      {result ? (
        <section className="space-y-3" aria-live="polite">
          <Card>
            <CardContent className="space-y-1 p-4">
              <Badge tone={FIT_WORDS[result.pitch.fit].tone}>
                {FIT_WORDS[result.pitch.fit].label}
              </Badge>
              <p className="text-sm text-fg">{result.pitch.fit_reason}</p>
            </CardContent>
          </Card>

          {result.refused ? (
            <Card>
              <CardContent className="p-4 text-sm text-fg-muted">
                A draft was written and thrown away, because it said something you did not
                tell us: {result.refused} Try again, or write this one yourself.
              </CardContent>
            </Card>
          ) : null}

          {text ? (
            <Card>
              <CardContent className="space-y-3 p-4">
                {result.pitch.subject ? (
                  <p className="text-sm font-medium text-fg">{result.pitch.subject}</p>
                ) : null}
                <p className="whitespace-pre-wrap text-sm text-fg">
                  {result.pitch.message}
                </p>
                <div className="flex flex-wrap items-center gap-3">
                  <Button variant="ghost" size="sm" onClick={copy}>
                    {copied ? (
                      <Check aria-hidden className="size-4" />
                    ) : (
                      <Copy aria-hidden className="size-4" />
                    )}
                    {copied ? "Copied" : "Copy"}
                  </Button>
                  <span className="text-xs text-fg-muted">
                    No greeting or signature. Add your own.
                  </span>
                </div>
                {result.pitch.proof_used.length ? (
                  <p className="text-xs text-fg-muted">
                    Results quoted, as you wrote them:{" "}
                    {result.pitch.proof_used.join("; ")}
                  </p>
                ) : null}
              </CardContent>
            </Card>
          ) : null}

          {result.pitch.questions.length && result.pitch.fit !== "weak" ? (
            <Card>
              <CardContent className="space-y-1 p-4">
                <p className="text-sm font-medium text-fg">Find out before you send</p>
                <ul className="list-disc space-y-0.5 pl-5 text-sm text-fg-muted">
                  {result.pitch.questions.map((q) => (
                    <li key={q}>{q}</li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
