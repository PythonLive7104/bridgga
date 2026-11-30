"use client";

import {
  AlertTriangle,
  Check,
  Copy,
  Mail,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Wallet,
} from "lucide-react";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import type { DomainFinding, Mailbox, MailboxStatusName } from "@/lib/api/types";
import {
  useAIBudget,
  useCheckDomain,
  useConnectMailbox,
  useMailboxes,
  useSetAIBudget,
  useVerifyMailbox,
} from "@/lib/hooks/use-mailboxes";
import { cn, formatMoneyMinor } from "@/lib/utils";

/**
 * Mailboxes and the AI budget (PRD section 39, Gate U).
 *
 * Gate U named two things missing before anybody outside could be given a
 * login. Both are here.
 *
 * **Connecting a mailbox had no screen.** 3.2 built the whole send path —
 * credentials, warmup, sending windows, an SPF/DKIM/DMARC checker — behind
 * an API with nothing in front of it, so a tester could not get as far as
 * launching a campaign without somebody running curl for them.
 *
 * **Saving a credential does not connect a mailbox.** 3.2's rule is that a
 * mailbox is connected only when something proved it, so the form leaves it
 * `pending` and a separate Verify does the proving. The screen says which
 * state it is in rather than showing a green tick for a row that has never
 * sent anything.
 *
 * **The domain check reports three states, not two.** A record that could
 * not be looked up is not a record that is wrong, and telling somebody their
 * SPF is broken when the lookup timed out sends them to rewrite DNS that was
 * fine.
 *
 * **The AI budget lives here too**, next to the mailbox, because both answer
 * "what is this workspace allowed to spend and send" — and because a cap
 * that can refuse somebody's work should not be buried in a billing page
 * nobody opens.
 */

const STATUS_LABEL: Record<MailboxStatusName, string> = {
  pending: "Not verified yet",
  connected: "Connected",
  error: "Not working",
  paused: "Paused",
};

const STATUS_TONE: Record<
  MailboxStatusName,
  "neutral" | "positive" | "negative" | "cold"
> = {
  pending: "neutral",
  connected: "positive",
  error: "negative",
  paused: "cold",
};

/** Providers that connect with a pasted key. The OAuth two are not here. */
const PROVIDERS = [
  { value: "resend", label: "Resend", hint: "Paste an API key beginning re_" },
  { value: "sendgrid", label: "SendGrid", hint: "Paste an API key beginning SG." },
  { value: "postmark", label: "Postmark", hint: "Paste a server token" },
  { value: "mailgun", label: "Mailgun", hint: "Paste an SMTP password" },
  { value: "ses", label: "Amazon SES", hint: "Paste SMTP credentials" },
  { value: "smtp", label: "Any SMTP server", hint: "Host, port, username and password" },
];

function DomainRow({ finding }: { finding: DomainFinding }) {
  // Three states, not two. "Could not be looked up" is not "wrong", and
  // conflating them sends somebody to rewrite DNS that was fine.
  const icon =
    finding.status === "pass" ? (
      <ShieldCheck className="mt-0.5 size-4 shrink-0 text-positive" aria-hidden />
    ) : finding.status === "unknown" ? (
      <AlertTriangle className="mt-0.5 size-4 shrink-0 text-fg-subtle" aria-hidden />
    ) : (
      <ShieldAlert
        className={cn(
          "mt-0.5 size-4 shrink-0",
          finding.status === "warn" ? "text-signal-warm" : "text-negative",
        )}
        aria-hidden
      />
    );

  return (
    <li className="flex items-start gap-2 py-1 text-sm">
      {icon}
      <div className="min-w-0">
        <p className="font-medium text-fg">{finding.label}</p>
        <p className="text-xs text-fg-subtle">{finding.detail}</p>
        {/* Only present for warn and fail: there is nothing to fix when a
            record passes, and the API leaves it empty. */}
        {finding.fix ? (
          <p className="mt-1 rounded bg-bg-subtle px-2 py-1 font-mono text-[11px] break-all text-fg-muted">
            {finding.fix}
          </p>
        ) : null}
      </div>
    </li>
  );
}

function MailboxCard({ mailbox }: { mailbox: Mailbox }) {
  const verify = useVerifyMailbox();
  const checkDomain = useCheckDomain();
  const [copied, setCopied] = React.useState(false);

  const findings = mailbox.domain_report?.findings ?? [];

  async function copyWebhook() {
    if (!mailbox.webhook_url) return;
    try {
      await navigator.clipboard.writeText(
        `${window.location.origin}${mailbox.webhook_url}`,
      );
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  return (
    <Card>
      <CardContent className="p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="flex items-center gap-2 truncate text-sm font-medium text-fg">
              <Mail className="size-4 shrink-0 text-fg-subtle" aria-hidden />
              {mailbox.email_address}
            </p>
            <p className="mt-0.5 text-xs text-fg-subtle">
              {mailbox.provider} · {mailbox.timezone_name} ·{" "}
              {mailbox.send_window_start.slice(0, 5)}–
              {mailbox.send_window_end.slice(0, 5)}
            </p>
          </div>
          <Badge tone={STATUS_TONE[mailbox.status]}>{STATUS_LABEL[mailbox.status]}</Badge>
        </div>

        {mailbox.last_error ? (
          <p className="mt-2 text-xs text-negative">{mailbox.last_error}</p>
        ) : null}

        {/* Saving a key does not connect a mailbox. Something has to prove
            it works, and until it has, the row says so. */}
        {mailbox.status !== "connected" ? (
          <p className="mt-3 flex items-start gap-2 rounded-lg border border-border bg-bg-subtle p-2.5 text-xs text-fg-muted">
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden />A stored
            credential is not a working one. Verify it before launching anything —
            campaigns will not send from a mailbox nothing has proved.
          </p>
        ) : null}

        <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-xs">
          <div className="flex gap-1.5">
            <dt className="text-fg-subtle">Today</dt>
            <dd className="tabular text-fg-muted">
              {mailbox.allowance_today} left of {mailbox.daily_limit}
              {mailbox.is_warming_up ? " (warming up)" : ""}
            </dd>
          </div>
          <div className="flex gap-1.5">
            <dt className="text-fg-subtle">Sent</dt>
            <dd className="tabular text-fg-muted">{mailbox.sent_total}</dd>
          </div>
          {mailbox.sent_total > 0 ? (
            <div className="flex gap-1.5">
              <dt className="text-fg-subtle">Bounced</dt>
              <dd className="tabular text-fg-muted">
                {(mailbox.bounce_rate * 100).toFixed(1)}%
              </dd>
            </div>
          ) : null}
        </dl>

        {mailbox.reputation_warning ? (
          <p className="mt-2 flex items-start gap-2 text-xs text-negative">
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden />
            {mailbox.reputation_warning}
          </p>
        ) : null}

        {findings.length > 0 ? (
          <div className="mt-3 border-t border-border pt-3">
            <p className="mb-1 text-xs font-medium tracking-wider text-fg-subtle uppercase">
              Sending domain
            </p>
            <ul>
              {findings.map((finding) => (
                <DomainRow key={finding.id} finding={finding} />
              ))}
            </ul>
          </div>
        ) : null}

        {mailbox.webhook_url ? (
          <div className="mt-3 border-t border-border pt-3">
            <p className="mb-1 text-xs font-medium tracking-wider text-fg-subtle uppercase">
              Webhook
            </p>
            <div className="flex items-center gap-2">
              <code className="min-w-0 flex-1 truncate rounded bg-bg-subtle px-2 py-1 text-[11px] text-fg-muted">
                {mailbox.webhook_url}
              </code>
              <Button variant="ghost" size="sm" onClick={() => void copyWebhook()}>
                {copied ? (
                  <Check className="size-3.5" aria-hidden />
                ) : (
                  <Copy className="size-3.5" aria-hidden />
                )}
                {copied ? "Copied" : "Copy"}
              </Button>
            </div>
            <p className="mt-1 text-xs text-fg-subtle">
              Paste this into your provider so replies and bounces reach the inbox.
              {!mailbox.has_webhook_secret
                ? " Add the signing secret the provider shows you — an unsigned webhook is refused."
                : ""}
            </p>
          </div>
        ) : null}

        <div className="mt-3 flex flex-wrap gap-2">
          <Button
            variant="secondary"
            size="sm"
            loading={verify.isPending}
            onClick={() => verify.mutate(mailbox.id)}
          >
            <RefreshCw className="size-3.5" aria-hidden />
            {mailbox.status === "connected" ? "Verify again" : "Verify"}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            loading={checkDomain.isPending}
            onClick={() => checkDomain.mutate(mailbox.id)}
          >
            Check the domain
          </Button>
        </div>

        {verify.isError ? (
          <p className="mt-2 text-xs text-negative">
            That did not work. The credential or the host is wrong — nothing was changed.
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}

function ConnectForm({ onDone }: { onDone: () => void }) {
  const connect = useConnectMailbox();
  const [provider, setProvider] = React.useState("resend");
  const [email, setEmail] = React.useState("");
  const [secret, setSecret] = React.useState("");
  const [host, setHost] = React.useState("");
  const [username, setUsername] = React.useState("");

  const chosen = PROVIDERS.find((item) => item.value === provider);
  const needsHost = provider === "smtp";

  return (
    <Card>
      <CardHeader>
        <CardTitle>Connect a mailbox</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 pt-0">
        <div>
          <label className="mb-1 block text-xs text-fg-subtle" htmlFor="provider">
            Provider
          </label>
          <select
            id="provider"
            value={provider}
            onChange={(event) => setProvider(event.target.value)}
            className="w-full rounded-[var(--radius-control)] border border-border bg-surface px-3 py-2 text-sm text-fg"
          >
            {PROVIDERS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
          {/* Gmail and Microsoft are absent on purpose, and the reason is
              stated below rather than left as a gap in the list. */}
          <p className="mt-1 text-xs text-fg-subtle">{chosen?.hint}</p>
        </div>

        <Input
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          placeholder="you@yourcompany.com"
          type="email"
          aria-label="The address campaigns send from"
        />
        {needsHost ? (
          <>
            <Input
              value={host}
              onChange={(event) => setHost(event.target.value)}
              placeholder="smtp.yourhost.com"
              aria-label="SMTP host"
            />
            <Input
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              placeholder="SMTP username"
              aria-label="SMTP username"
            />
          </>
        ) : null}
        <Input
          value={secret}
          onChange={(event) => setSecret(event.target.value)}
          placeholder="API key or password"
          type="password"
          aria-label="Credential"
        />

        <p className="text-xs text-fg-subtle">
          Stored encrypted and never shown again. Saving it does not connect the mailbox —
          the next step proves it works.
        </p>

        <div className="flex gap-2">
          <Button
            loading={connect.isPending}
            disabled={!email.includes("@") || !secret}
            onClick={() =>
              connect.mutate(
                {
                  provider,
                  email_address: email,
                  secret,
                  ...(needsHost ? { host, username } : {}),
                },
                { onSuccess: onDone },
              )
            }
          >
            Save and continue
          </Button>
          <Button variant="ghost" onClick={onDone}>
            Cancel
          </Button>
        </div>

        {connect.isError ? (
          <p className="text-sm text-negative">
            That could not be saved. Check the address and the credential.
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}

function Budget() {
  const budget = useAIBudget();
  const setBudget = useSetAIBudget();
  const [editing, setEditing] = React.useState(false);
  const [amount, setAmount] = React.useState("");

  const data = budget.data;
  if (budget.isLoading || !data) {
    return <div className="h-32 animate-pulse rounded-xl bg-bg-subtle" aria-busy />;
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Wallet className="size-4 text-fg-subtle" aria-hidden />
          AI budget
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 pt-0">
        {data.capped ? (
          <>
            <p className="tabular text-2xl font-semibold text-fg">
              {formatMoneyMinor(data.spent_minor, "USD")}
              <span className="text-base font-normal text-fg-subtle">
                {" "}
                of {formatMoneyMinor(data.cap_minor ?? 0, "USD")}
              </span>
            </p>
            <div
              className="h-1.5 w-full overflow-hidden rounded-full bg-bg-subtle"
              role="progressbar"
              aria-valuenow={data.used_percent ?? 0}
              aria-valuemin={0}
              aria-valuemax={100}
            >
              <div
                className={cn(
                  "h-full rounded-full",
                  (data.used_percent ?? 0) >= 90 ? "bg-negative" : "bg-accent",
                )}
                style={{ width: `${Math.min(data.used_percent ?? 0, 100)}%` }}
              />
            </div>
            <p className="text-xs text-fg-subtle">
              Resets{" "}
              {data.period_end
                ? new Date(data.period_end).toLocaleDateString(undefined, {
                    day: "numeric",
                    month: "long",
                  })
                : "next period"}
              .{" "}
              {/* Stated, not hidden: claiming an exact ceiling would be
                     false and the first person to see it exceeded would stop
                     trusting the rest of the page. */}
              {data.overshoot}
            </p>
          </>
        ) : (
          <p className="text-sm text-fg-muted">
            No cap. Every AI feature will run for as long as the bill allows, which is
            nobody watching it.
          </p>
        )}

        {editing ? (
          <div className="flex flex-wrap items-center gap-2">
            <Input
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              placeholder="50.00"
              aria-label="Budget in dollars"
              className="w-28"
            />
            <Button
              size="sm"
              loading={setBudget.isPending}
              onClick={() =>
                setBudget.mutate(
                  { cap_minor: Math.round(Number(amount || 0) * 100) },
                  { onSuccess: () => setEditing(false) },
                )
              }
            >
              Set
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() =>
                setBudget.mutate(
                  { cap_minor: null },
                  { onSuccess: () => setEditing(false) },
                )
              }
            >
              Remove the cap
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </div>
        ) : (
          <Button variant="secondary" size="sm" onClick={() => setEditing(true)}>
            Change
          </Button>
        )}

        {setBudget.isError ? (
          <p className="text-xs text-negative">
            That was refused. A budget of zero would stop every AI feature — remove the
            cap instead if that is what you meant.
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}

export default function IntegrationsPage() {
  const { mailboxes, isLoading } = useMailboxes();
  const [connecting, setConnecting] = React.useState(false);

  return (
    <div className="mx-auto w-full max-w-4xl px-4 py-8">
      <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-fg">Integrations</h1>
          <p className="mt-1 text-sm text-fg-subtle">
            The mailbox campaigns send from, and what this workspace may spend on AI.
          </p>
        </div>
        {!connecting ? (
          <Button size="sm" onClick={() => setConnecting(true)}>
            <Plus className="size-4" aria-hidden />
            Connect a mailbox
          </Button>
        ) : null}
      </header>

      <div className="grid gap-5 lg:grid-cols-[1fr_18rem]">
        <div className="space-y-4">
          {connecting ? <ConnectForm onDone={() => setConnecting(false)} /> : null}

          {isLoading ? (
            <div className="h-40 animate-pulse rounded-xl bg-bg-subtle" aria-busy />
          ) : mailboxes.length === 0 && !connecting ? (
            <EmptyState
              title="No mailbox connected"
              description={
                "Campaigns send from your own mailbox, through your own provider, " +
                "under your own domain. Nothing can be launched until one is " +
                "connected and verified."
              }
              action={
                <Button onClick={() => setConnecting(true)}>Connect a mailbox</Button>
              }
            />
          ) : (
            mailboxes.map((mailbox) => <MailboxCard key={mailbox.id} mailbox={mailbox} />)
          )}

          {/* The two that cannot be connected, named rather than missing.
              A gap in the provider list is a question; this is an answer. */}
          <Card>
            <CardContent className="p-4 text-xs text-fg-subtle">
              <p className="mb-1 font-medium text-fg-muted">Gmail and Microsoft 365</p>
              <p>
                Not connectable yet. Both need an OAuth app registration, which needs a
                verified application at a public domain — and nothing is deployed yet.
                Until then they work as ordinary SMTP: use the &ldquo;Any SMTP
                server&rdquo; option with an app password.
              </p>
            </CardContent>
          </Card>
        </div>

        <Budget />
      </div>
    </div>
  );
}
