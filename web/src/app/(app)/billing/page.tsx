"use client";

import { useLocale, useTranslations } from "next-intl";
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

function money(minor: number, currency: string, locale: string) {
  return new Intl.NumberFormat(locale, { style: "currency", currency }).format(
    minor / 100,
  );
}

export default function BillingPage() {
  const t = useTranslations("billing");
  const locale = useLocale();
  const day = (value: string) => new Date(value).toLocaleDateString(locale);
  const usd = (minor: number, currency: string) => money(minor, currency, locale);
  const limit = (
    n: number | null,
    key: "seats" | "workspaces" | "websites" | "prospectsMonth",
  ) => {
    const noun = t(key, { count: n ?? 0 });
    return n === null ? t("unlimited", { noun }) : `${n.toLocaleString(locale)} ${noun}`;
  };
  const { data, isLoading, isError } = useBilling();
  const change = useChangePlan();
  const cancel = useCancelSubscription();
  const saveProfile = useSaveBillingProfile();
  const [profile, setProfile] = useState<BillingOverview["profile"] | null>(null);

  useEffect(() => {
    if (data) setProfile(data.profile);
  }, [data]);

  if (isLoading) return <p className="text-sm text-fg-muted">{t("loading")}</p>;
  if (isError || !data) return <p className="text-sm text-negative">{t("loadFailed")}</p>;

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
        <h1 className="text-xl font-semibold text-fg">{t("title")}</h1>
        <p className="text-sm text-fg-muted">{t("intro")}</p>
      </header>

      {!data.payments_enabled ? (
        <Card className="border-signal-warm p-4 text-sm text-fg">{t("paymentsOff")}</Card>
      ) : null}

      {sub?.status === "past_due" ? (
        <Card className="border-negative p-4 text-sm">
          <strong className="text-negative">{t("pastDueTitle")}</strong>{" "}
          {sub.grace_ends_at ? t("pastDueBody", { date: day(sub.grace_ends_at) }) : null}
        </Card>
      ) : null}

      <Card className="space-y-2 p-4">
        <div className="flex items-center gap-2">
          <h2 className="font-medium text-fg">
            {t("currentPlan", { plan: sub?.plan_name ?? t("none") })}
          </h2>
          {sub ? (
            <Badge>
              {t.has(`subStatus.${sub.status}`)
                ? t(`subStatus.${sub.status}`)
                : sub.status.replace("_", " ")}
            </Badge>
          ) : null}
        </div>
        {sub?.current_period_end ? (
          <p className="text-sm text-fg-muted">
            {sub.cancel_at_period_end
              ? t("endsOn", { date: day(sub.current_period_end) })
              : sub.pending_plan
                ? t("movesTo", {
                    plan: sub.pending_plan,
                    date: day(sub.current_period_end),
                  })
                : t("renews", { date: day(sub.current_period_end) })}
          </p>
        ) : (
          <p className="text-sm text-fg-muted">{t("noDue")}</p>
        )}
        {data.card ? (
          <p className="text-sm text-fg-muted">
            {t("cardOnFile", { brand: data.card.brand, last4: data.card.last4 })}
          </p>
        ) : sub && sub.plan !== "free" ? (
          <p className="text-sm text-fg-muted">{t("noCard")}</p>
        ) : null}
        {sub && sub.plan !== "free" ? (
          sub.cancel_at_period_end || sub.pending_plan ? (
            <Button variant="secondary" size="sm" onClick={() => cancel.mutate("resume")}>
              {t("keepPlan")}
            </Button>
          ) : (
            <Button variant="ghost" size="sm" onClick={() => cancel.mutate("cancel")}>
              {t("cancelEnd")}
            </Button>
          )
        ) : null}
        {cancel.isError ? (
          <p className="text-sm text-negative">{cancel.error.message}</p>
        ) : null}
      </Card>

      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {data.plans.map((plan) => (
          <Card key={plan.tier} className="flex flex-col gap-2 p-4">
            <h3 className="font-medium text-fg">{plan.name}</h3>
            <p className="text-2xl font-semibold text-fg">
              {plan.amount_minor === 0
                ? t("free")
                : usd(plan.amount_minor, plan.currency)}
              {plan.amount_minor > 0 ? (
                <span className="text-sm font-normal text-fg-muted">{t("perMonth")}</span>
              ) : null}
            </p>
            <p className="text-xs text-fg-muted">{plan.description}</p>
            <ul className="space-y-0.5 text-xs text-fg-muted">
              <li>{limit(plan.max_seats, "seats")}</li>
              <li>{limit(plan.max_workspaces, "workspaces")}</li>
              <li>{limit(plan.max_websites, "websites")}</li>
              <li>{limit(plan.max_prospects_per_month, "prospectsMonth")}</li>
              <li>
                {t("aiBudget", {
                  value:
                    plan.ai_monthly_cap_minor === null
                      ? t("aiUnlimited")
                      : t("aiCap", { amount: usd(plan.ai_monthly_cap_minor, "USD") }),
                })}
              </li>
            </ul>
            <div className="mt-auto pt-2">
              {plan.action === "current" ? (
                <Badge>{t("yourPlan")}</Badge>
              ) : plan.action === "upgrade" ? (
                <>
                  <Button
                    size="sm"
                    onClick={() => choose(plan)}
                    disabled={!data.payments_enabled || change.isPending}
                  >
                    {t("upgrade")}
                  </Button>
                  {plan.due_now_minor !== null ? (
                    <p className="mt-1 text-xs text-fg-muted">
                      {t("payNow", { amount: usd(plan.due_now_minor, plan.currency) })}
                      {sub?.current_period_end && sub.plan !== "free"
                        ? t("prorated")
                        : ""}
                      .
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
                  {t("switchAtRenewal")}
                </Button>
              ) : null}
            </div>
          </Card>
        ))}
      </section>
      {change.isError ? (
        <p className="text-sm text-negative">{change.error.message}</p>
      ) : null}
      {change.isSuccess && change.data.scheduled ? (
        <p className="text-sm text-fg-muted">{t("scheduled")}</p>
      ) : null}
      <p className="text-xs text-fg-muted">{t("enterprise")}</p>

      <Card className="space-y-3 p-4">
        <h2 className="font-medium text-fg">{t("details")}</h2>
        <p className="text-sm text-fg-muted">{t("detailsHint")}</p>
        {profile ? (
          <div className="grid gap-3 sm:grid-cols-2">
            {(["legal_name", "billing_email", "tax_id", "country"] as const).map(
              (field) => (
                <label key={field} className="text-sm text-fg">
                  {t(field)}
                  <Input
                    value={profile[field]}
                    onChange={(e) => setProfile({ ...profile, [field]: e.target.value })}
                    className="mt-1"
                  />
                </label>
              ),
            )}
            <label className="text-sm text-fg sm:col-span-2">
              {t("address")}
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
            {t("save")}
          </Button>
          {saveProfile.isSuccess ? (
            <span className="text-sm text-fg-muted">{t("saved")}</span>
          ) : null}
          {saveProfile.isError ? (
            <span className="text-sm text-negative">{saveProfile.error.message}</span>
          ) : null}
        </div>
      </Card>

      <Card className="p-0">
        <h2 className="px-4 pt-4 font-medium text-fg">{t("payments")}</h2>
        {data.payments.length === 0 ? (
          <p className="p-4 text-sm text-fg-muted">{t("noPayments")}</p>
        ) : (
          <table className="mt-2 w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-xs text-fg-muted">
                <th className="px-4 py-2 font-medium">{t("colDate")}</th>
                <th className="px-4 py-2 font-medium">{t("colFor")}</th>
                <th className="px-4 py-2 font-medium">{t("colAmount")}</th>
                <th className="px-4 py-2 font-medium">{t("colStatus")}</th>
              </tr>
            </thead>
            <tbody>
              {data.payments.map((p) => (
                <tr key={p.id} className="border-b border-border last:border-0">
                  <td className="px-4 py-2 text-fg-muted">
                    {day(p.paid_at ?? p.created_at)}
                  </td>
                  <td className="px-4 py-2 text-fg">
                    {p.description || p.plan}
                    {p.receipt_number ? (
                      <span className="block text-xs text-fg-muted">
                        {p.receipt_number}
                      </span>
                    ) : null}
                  </td>
                  <td className="px-4 py-2 text-fg">{usd(p.amount_minor, p.currency)}</td>
                  <td className="px-4 py-2">
                    {t.has(`payStatus.${p.status}`)
                      ? t(`payStatus.${p.status}`)
                      : p.status}
                    {p.pay_url ? (
                      <a className="ml-2 text-accent hover:underline" href={p.pay_url}>
                        {t("pay")}
                      </a>
                    ) : null}
                    {p.failure_reason ? (
                      <span className="block text-xs text-negative">
                        {p.failure_reason}
                      </span>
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
