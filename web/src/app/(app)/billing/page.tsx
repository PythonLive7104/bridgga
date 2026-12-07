"use client";

import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  useBilling,
  useCancelSubscription,
  useChangePlan,
  useSaveBillingProfile,
  type BillingOverview,
  type BillingPlan,
} from "@/lib/hooks/use-billing";

function money(minor: number, currency: string) {
  return new Intl.NumberFormat("en", { style: "currency", currency }).format(minor / 100);
}

function limit(n: number | null, noun: string) {
  return n === null ? `Unlimited ${noun}` : `${n.toLocaleString()} ${noun}`;
}

const STATUS_WORDS: Record<string, string> = {
  pending: "Waiting for payment",
  succeeded: "Paid",
  failed: "Failed",
  expired: "Expired",
  mismatch: "Needs review",
  refunded: "Refunded",
};

export default function BillingPage() {
  const { data, isLoading, isError } = useBilling();
  const change = useChangePlan();
  const cancel = useCancelSubscription();
  const saveProfile = useSaveBillingProfile();
  const [profile, setProfile] = useState<BillingOverview["profile"] | null>(null);

  useEffect(() => {
    if (data) setProfile(data.profile);
  }, [data]);

  if (isLoading) return <p className="text-sm text-fg-muted">Loading…</p>;
  if (isError || !data) return <p className="text-sm text-negative">Could not load billing.</p>;

  const sub = data.subscription;
  const choose = (plan: BillingPlan) =>
    change.mutate(plan.tier, {
      onSuccess: (r) => {
        if (r.checkout_url) window.location.href = r.checkout_url;
      },
    });

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <header>
        <h1 className="text-xl font-semibold text-fg">Billing</h1>
        <p className="text-sm text-fg-muted">Your plan, your card and your receipts.</p>
      </header>

      {!data.payments_enabled ? (
        <Card className="border-signal-warm p-4 text-sm text-fg">
          Payments are not switched on for this server yet, so plans cannot be bought. Nothing
          here is charged.
        </Card>
      ) : null}

      {sub?.status === "past_due" ? (
        <Card className="border-negative p-4 text-sm">
          <strong className="text-negative">Your last payment did not go through.</strong>{" "}
          {sub.grace_ends_at
            ? `Pay before ${new Date(sub.grace_ends_at).toLocaleDateString()} to keep your plan; after that the workspace moves to Free. Your data is not deleted.`
            : null}
        </Card>
      ) : null}

      <Card className="space-y-2 p-4">
        <div className="flex items-center gap-2">
          <h2 className="font-medium text-fg">Current plan: {sub?.plan_name ?? "none"}</h2>
          {sub ? <Badge>{sub.status.replace("_", " ")}</Badge> : null}
        </div>
        {sub?.current_period_end ? (
          <p className="text-sm text-fg-muted">
            {sub.cancel_at_period_end
              ? `Ends on ${new Date(sub.current_period_end).toLocaleDateString()}. You keep everything until then.`
              : sub.pending_plan
                ? `Moves to ${sub.pending_plan} on ${new Date(sub.current_period_end).toLocaleDateString()}.`
                : `Renews on ${new Date(sub.current_period_end).toLocaleDateString()}.`}
          </p>
        ) : (
          <p className="text-sm text-fg-muted">No payment is due.</p>
        )}
        {data.card ? (
          <p className="text-sm text-fg-muted">
            Card on file: {data.card.brand} ending {data.card.last4}.
          </p>
        ) : sub && sub.plan !== "free" ? (
          <p className="text-sm text-fg-muted">
            No card is saved. At renewal we will email you a payment link.
          </p>
        ) : null}
        {sub && sub.plan !== "free" ? (
          sub.cancel_at_period_end || sub.pending_plan ? (
            <Button variant="secondary" size="sm" onClick={() => cancel.mutate("resume")}>
              Keep my plan
            </Button>
          ) : (
            <Button variant="ghost" size="sm" onClick={() => cancel.mutate("cancel")}>
              Cancel at the end of the period
            </Button>
          )
        ) : null}
        {cancel.isError ? <p className="text-sm text-negative">{cancel.error.message}</p> : null}
      </Card>

      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {data.plans.map((plan) => (
          <Card key={plan.tier} className="flex flex-col gap-2 p-4">
            <h3 className="font-medium text-fg">{plan.name}</h3>
            <p className="text-2xl font-semibold text-fg">
              {plan.amount_minor === 0 ? "Free" : money(plan.amount_minor, plan.currency)}
              {plan.amount_minor > 0 ? (
                <span className="text-sm font-normal text-fg-muted"> /month</span>
              ) : null}
            </p>
            <p className="text-xs text-fg-muted">{plan.description}</p>
            <ul className="space-y-0.5 text-xs text-fg-muted">
              <li>{limit(plan.max_seats, "seats")}</li>
              <li>{limit(plan.max_workspaces, "workspaces")}</li>
              <li>{limit(plan.max_websites, "websites")}</li>
              <li>{limit(plan.max_prospects_per_month, "prospects a month")}</li>
              <li>
                AI budget{" "}
                {plan.ai_monthly_cap_minor === null
                  ? "unlimited"
                  : `${money(plan.ai_monthly_cap_minor, "USD")} a month`}
              </li>
            </ul>
            <div className="mt-auto pt-2">
              {plan.action === "current" ? (
                <Badge>Your plan</Badge>
              ) : plan.action === "upgrade" ? (
                <>
                  <Button
                    size="sm"
                    onClick={() => choose(plan)}
                    disabled={!data.payments_enabled || change.isPending}
                  >
                    Upgrade
                  </Button>
                  {plan.due_now_minor !== null ? (
                    <p className="mt-1 text-xs text-fg-muted">
                      Pay {money(plan.due_now_minor, plan.currency)} now
                      {sub?.current_period_end && sub.plan !== "free" ? " (prorated)" : ""}.
                    </p>
                  ) : null}
                </>
              ) : plan.action === "downgrade" ? (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => choose(plan)}
                  disabled={change.isPending}
                >
                  Switch at renewal
                </Button>
              ) : null}
            </div>
          </Card>
        ))}
      </section>
      {change.isError ? <p className="text-sm text-negative">{change.error.message}</p> : null}
      {change.isSuccess && change.data.scheduled ? (
        <p className="text-sm text-fg-muted">Scheduled for the end of this period.</p>
      ) : null}
      <p className="text-xs text-fg-muted">
        Enterprise plans are arranged with us directly.
      </p>

      <Card className="space-y-3 p-4">
        <h2 className="font-medium text-fg">Billing details</h2>
        <p className="text-sm text-fg-muted">Shown on your receipts.</p>
        {profile ? (
          <div className="grid gap-3 sm:grid-cols-2">
            {(
              [
                ["legal_name", "Company name"],
                ["billing_email", "Billing email"],
                ["tax_id", "Tax ID"],
                ["country", "Country (2 letters)"],
              ] as const
            ).map(([field, label]) => (
              <label key={field} className="text-sm text-fg">
                {label}
                <Input
                  value={profile[field]}
                  onChange={(e) => setProfile({ ...profile, [field]: e.target.value })}
                  className="mt-1"
                />
              </label>
            ))}
            <label className="text-sm text-fg sm:col-span-2">
              Address
              <Input
                value={profile.address}
                onChange={(e) => setProfile({ ...profile, address: e.target.value })}
                className="mt-1"
              />
            </label>
          </div>
        ) : null}
        <div className="flex items-center gap-3">
          <Button
            size="sm"
            onClick={() => profile && saveProfile.mutate(profile)}
            disabled={saveProfile.isPending}
          >
            Save details
          </Button>
          {saveProfile.isSuccess ? <span className="text-sm text-fg-muted">Saved.</span> : null}
          {saveProfile.isError ? (
            <span className="text-sm text-negative">{saveProfile.error.message}</span>
          ) : null}
        </div>
      </Card>

      <Card className="p-0">
        <h2 className="px-4 pt-4 font-medium text-fg">Payments and receipts</h2>
        {data.payments.length === 0 ? (
          <p className="p-4 text-sm text-fg-muted">No payments yet.</p>
        ) : (
          <table className="mt-2 w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-xs text-fg-muted">
                <th className="px-4 py-2 font-medium">Date</th>
                <th className="px-4 py-2 font-medium">For</th>
                <th className="px-4 py-2 font-medium">Amount</th>
                <th className="px-4 py-2 font-medium">Status</th>
              </tr>
            </thead>
            <tbody>
              {data.payments.map((p) => (
                <tr key={p.id} className="border-b border-border last:border-0">
                  <td className="px-4 py-2 text-fg-muted">
                    {new Date(p.paid_at ?? p.created_at).toLocaleDateString()}
                  </td>
                  <td className="px-4 py-2 text-fg">
                    {p.description || p.plan}
                    {p.receipt_number ? (
                      <span className="block text-xs text-fg-muted">{p.receipt_number}</span>
                    ) : null}
                  </td>
                  <td className="px-4 py-2 text-fg">{money(p.amount_minor, p.currency)}</td>
                  <td className="px-4 py-2">
                    {STATUS_WORDS[p.status] ?? p.status}
                    {p.pay_url ? (
                      <a className="ml-2 text-accent hover:underline" href={p.pay_url}>
                        Pay
                      </a>
                    ) : null}
                    {p.failure_reason ? (
                      <span className="block text-xs text-negative">{p.failure_reason}</span>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <ul className="space-y-1 text-xs text-fg-muted">
        {data.notes.map((n) => (
          <li key={n}>{n}</li>
        ))}
      </ul>
    </div>
  );
}
