"use client";

import { Plus, Sparkles, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api/client";
import type { ApprovalMode } from "@/lib/api/types";
import {
  NobodyEnrolled,
  useContactablePeople,
  useCreateCampaign,
  useDraftCampaign,
  type DraftStep,
} from "@/lib/hooks/use-campaigns";
import { useMailboxes } from "@/lib/hooks/use-mailboxes";

/**
 * A new campaign: what to say, from which mailbox, to whom.
 *
 * Saving makes a draft and sends nothing. The campaign's own page runs the
 * checks, and launching is a separate, deliberate press there.
 */

const MAX_STEPS = 3;
const FIELD =
  "w-full rounded-[var(--radius-control)] border border-border bg-surface px-3 py-2 text-sm text-fg placeholder:text-fg-subtle";

export default function NewCampaignPage() {
  const t = useTranslations("campaignNew");
  const router = useRouter();
  const { mailboxes, isLoading: loadingMailboxes } = useMailboxes();
  const { people, isLoading: loadingPeople } = useContactablePeople();
  const draft = useDraftCampaign();
  const create = useCreateCampaign();

  const usable = mailboxes.filter((m) => m.status === "connected");

  const [name, setName] = React.useState("");
  const [brief, setBrief] = React.useState("");
  const [steps, setSteps] = React.useState<DraftStep[]>([
    { subject: "", body: "", delay_days: 0 },
  ]);
  const [mailbox, setMailbox] = React.useState("");
  const [approval, setApproval] = React.useState<ApprovalMode>("manual");
  const [personalize, setPersonalize] = React.useState(false);
  const [chosen, setChosen] = React.useState<string[]>([]);

  const mailboxId = mailbox || usable[0]?.id || "";
  const complete =
    Boolean(name.trim() && mailboxId && chosen.length) &&
    steps.every((step) => step.subject.trim() && step.body.trim());

  const change = (index: number, patch: Partial<DraftStep>) =>
    setSteps((rows) => rows.map((row, i) => (i === index ? { ...row, ...patch } : row)));

  async function writeForMe() {
    const result = await draft.mutateAsync(brief).catch(() => null);
    if (!result?.usable || !result.plan) return;
    const sequence = [...result.plan.sequence].sort((a, b) => a.position - b.position);
    setSteps(
      sequence
        .slice(0, MAX_STEPS)
        .map(({ subject, body, delay_days }) => ({ subject, body, delay_days })),
    );
    setName((current) => current || result.plan?.name || "");
  }

  function save(event: React.FormEvent) {
    event.preventDefault();
    create.mutate(
      {
        name: name.trim(),
        mailboxId,
        approvalMode: approval,
        personalizeMode: personalize ? "first_step" : "none",
        steps,
        personIds: chosen,
      },
      { onSuccess: ({ campaign }) => router.push(`/campaigns/${campaign.id}`) },
    );
  }

  const failure = () => {
    const error = create.error;
    if (error instanceof NobodyEnrolled)
      return [t("nobodyEnrolled"), ...error.reasons].join(" ");
    if (error instanceof ApiError) {
      const fields = Object.values(error.fieldErrors).flat();
      return fields.length ? fields.join(" ") : error.message;
    }
    return t("failed");
  };

  return (
    <div className="mx-auto w-full max-w-3xl px-4 py-8">
      <header className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight text-fg">{t("title")}</h1>
        <p className="mt-1 text-sm text-fg-subtle">{t("subtitle")}</p>
      </header>

      {loadingMailboxes || loadingPeople ? (
        <div className="h-40 animate-pulse rounded-xl bg-bg-subtle" aria-busy />
      ) : !usable.length || !people.length ? (
        // Both are needed before anybody can be added, so say which is missing
        // rather than letting the form be filled in and then refused.
        <Card>
          <CardContent className="space-y-3 p-5">
            {!usable.length ? (
              <p className="text-sm text-fg">
                {t("needMailbox")}{" "}
                <Link href="/integrations" className="text-accent hover:underline">
                  {t("connectMailbox")}
                </Link>
              </p>
            ) : null}
            {!people.length ? (
              <p className="text-sm text-fg">
                {t("needPeople")}{" "}
                <Link href="/prospects/import" className="text-accent hover:underline">
                  {t("importList")}
                </Link>
              </p>
            ) : null}
          </CardContent>
        </Card>
      ) : (
        <form onSubmit={save} className="space-y-4">
          <Card>
            <CardContent className="space-y-4 p-5">
              <Input
                label={t("name")}
                value={name}
                maxLength={200}
                onChange={(e) => setName(e.target.value)}
              />
              <label className="block space-y-1.5">
                <span className="text-sm font-medium text-fg">{t("brief")}</span>
                <textarea
                  className={FIELD}
                  rows={2}
                  maxLength={2000}
                  value={brief}
                  placeholder={t("briefPlaceholder")}
                  onChange={(e) => setBrief(e.target.value)}
                />
              </label>
              <div className="flex flex-wrap items-center gap-3">
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => void writeForMe()}
                  loading={draft.isPending}
                  disabled={!brief.trim()}
                >
                  <Sparkles className="size-4" aria-hidden />
                  {t("writeForMe")}
                </Button>
                <span className="text-xs text-fg-subtle">{t("usesCredits")}</span>
              </div>
              {draft.data && !draft.data.usable ? (
                <p role="alert" className="text-sm text-negative">
                  {draft.data.problems.join(" ")}
                </p>
              ) : null}
              {draft.isError ? (
                <p role="alert" className="text-sm text-negative">
                  {draft.error.message}
                </p>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{t("messages")}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-5 pt-0">
              <p className="text-sm text-fg-subtle">{t("asTyped")}</p>
              {steps.map((step, index) => (
                <fieldset key={index} className="space-y-3">
                  <div className="flex items-center justify-between gap-3">
                    <legend className="text-sm font-semibold text-fg">
                      {index === 0 ? t("first") : t("followUp", { number: index })}
                    </legend>
                    {index > 0 ? (
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() =>
                          setSteps((rows) => rows.filter((_, i) => i !== index))
                        }
                      >
                        <Trash2 className="size-4" aria-hidden />
                        {t("remove")}
                      </Button>
                    ) : null}
                  </div>
                  {index > 0 ? (
                    <Input
                      label={t("waitDays")}
                      type="number"
                      min={1}
                      max={365}
                      value={step.delay_days}
                      onChange={(e) =>
                        change(index, { delay_days: Number(e.target.value) })
                      }
                    />
                  ) : null}
                  <Input
                    label={t("subject")}
                    value={step.subject}
                    maxLength={500}
                    onChange={(e) => change(index, { subject: e.target.value })}
                  />
                  <label className="block space-y-1.5">
                    <span className="text-sm font-medium text-fg">{t("body")}</span>
                    <textarea
                      className={FIELD}
                      rows={7}
                      value={step.body}
                      onChange={(e) => change(index, { body: e.target.value })}
                    />
                  </label>
                </fieldset>
              ))}
              {steps.length < MAX_STEPS ? (
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={() =>
                    setSteps((rows) => [
                      ...rows,
                      { subject: "", body: "", delay_days: 3 },
                    ])
                  }
                >
                  <Plus className="size-4" aria-hidden />
                  {t("addFollowUp")}
                </Button>
              ) : null}
              <label className="flex items-start gap-2 text-sm text-fg">
                <input
                  type="checkbox"
                  className="mt-0.5 size-4 accent-[var(--color-accent)]"
                  checked={personalize}
                  onChange={(e) => setPersonalize(e.target.checked)}
                />
                <span>{t("personalize")}</span>
              </label>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{t("people")}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 pt-0">
              <label className="flex items-center gap-2 text-sm font-medium text-fg">
                <input
                  type="checkbox"
                  className="size-4 accent-[var(--color-accent)]"
                  checked={chosen.length === people.length}
                  onChange={(e) =>
                    setChosen(e.target.checked ? people.map((p) => p.id) : [])
                  }
                />
                {t("everyone", { count: people.length })}
              </label>
              <ul className="max-h-72 divide-y divide-border overflow-y-auto">
                {people.map((person) => (
                  <li key={person.id}>
                    <label className="flex items-center gap-2 py-2 text-sm">
                      <input
                        type="checkbox"
                        className="size-4 accent-[var(--color-accent)]"
                        checked={chosen.includes(person.id)}
                        onChange={() =>
                          setChosen((ids) =>
                            ids.includes(person.id)
                              ? ids.filter((id) => id !== person.id)
                              : [...ids, person.id],
                          )
                        }
                      />
                      <span className="text-fg">{person.company}</span>
                      <span className="truncate text-fg-subtle">{person.email}</span>
                    </label>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>

          <Card>
            <CardContent className="space-y-4 p-5">
              <label className="block space-y-1.5">
                <span className="text-sm font-medium text-fg">{t("sendFrom")}</span>
                <select
                  className={FIELD}
                  value={mailboxId}
                  onChange={(e) => setMailbox(e.target.value)}
                >
                  {usable.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.email_address}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block space-y-1.5">
                <span className="text-sm font-medium text-fg">{t("approval")}</span>
                <select
                  className={FIELD}
                  value={approval}
                  onChange={(e) => setApproval(e.target.value as ApprovalMode)}
                >
                  <option value="manual">{t("approveEvery")}</option>
                  <option value="review_first">{t("approveFirst")}</option>
                  <option value="automatic">{t("approveNone")}</option>
                </select>
              </label>
            </CardContent>
          </Card>

          {create.isError ? (
            <p role="alert" className="text-sm text-negative">
              {failure()}
            </p>
          ) : null}
          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" loading={create.isPending} disabled={!complete}>
              {t("save")}
            </Button>
            <span className="text-sm text-fg-subtle">{t("nothingSent")}</span>
          </div>
        </form>
      )}
    </div>
  );
}
