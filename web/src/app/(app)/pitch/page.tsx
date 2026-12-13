"use client";

import { Check, Copy } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { pitchErrorMessage, useDraftPitch } from "@/lib/hooks/use-pitch";
import { useSession } from "@/lib/hooks/use-session";

const FIT_TONE = {
  strong: "positive" as const,
  partial: "warm" as const,
  weak: "cold" as const,
};

/**
 * Reply to a job post (freelancer setup).
 *
 * Paste a post, get a draft written from your own services and results. There
 * is no Send button on purpose: you read it, change it and send it yourself.
 */
export default function PitchPage() {
  const t = useTranslations("pitch");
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
        <h1 className="text-xl font-semibold text-fg">{t("title")}</h1>
        <p className="text-sm text-fg-muted">{t("intro")}</p>
      </header>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          draft.mutate(post);
        }}
        className="space-y-3"
      >
        <label className="block space-y-1.5">
          <span className="text-sm font-medium text-fg">{t("post")}</span>
          <textarea
            value={post}
            onChange={(e) => setPost(e.target.value)}
            rows={9}
            maxLength={8000}
            disabled={!can("campaign.manage")}
            placeholder={t("placeholder")}
            className="w-full rounded-[var(--radius-control)] border border-border bg-bg p-3 text-sm text-fg"
          />
        </label>
        <div className="flex flex-wrap items-center gap-3">
          <Button
            type="submit"
            loading={draft.isPending}
            disabled={post.trim().length < 40}
          >
            {t("write")}
          </Button>
          <span className="text-xs text-fg-muted">{t("uses")}</span>
        </div>
        {draft.isError ? (
          <p role="alert" className="text-sm text-negative">
            {pitchErrorMessage(draft.error)}{" "}
            <Link href="/company-profile" className="underline">
              {t("company")}
            </Link>
          </p>
        ) : null}
      </form>

      {result ? (
        <section className="space-y-3" aria-live="polite">
          <Card>
            <CardContent className="space-y-1 p-4">
              <Badge tone={FIT_TONE[result.pitch.fit]}>
                {t(`fit.${result.pitch.fit}`)}
              </Badge>
              <p className="text-sm text-fg">{result.pitch.fit_reason}</p>
            </CardContent>
          </Card>

          {result.refused ? (
            <Card>
              <CardContent className="p-4 text-sm text-fg-muted">
                {t("refused", { reason: result.refused })}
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
                    {copied ? t("copied") : t("copy")}
                  </Button>
                  <span className="text-xs text-fg-muted">{t("noGreeting")}</span>
                </div>
                {result.pitch.proof_used.length ? (
                  <p className="text-xs text-fg-muted">
                    {t("proof", { results: result.pitch.proof_used.join("; ") })}
                  </p>
                ) : null}
              </CardContent>
            </Card>
          ) : null}

          {result.pitch.questions.length && result.pitch.fit !== "weak" ? (
            <Card>
              <CardContent className="space-y-1 p-4">
                <p className="text-sm font-medium text-fg">{t("findOut")}</p>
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
