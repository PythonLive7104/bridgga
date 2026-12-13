"use client";

import { UserMinus, UserRoundCheck } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { RecordPayment } from "@/components/revenue/record-payment";
import { StatTile } from "@/components/ui/stat-tile";
import type { Deal } from "@/lib/api/types";
import { useChurnCustomer, useCustomers, useDeals } from "@/lib/hooks/use-revenue";
import { cn, formatMoneyMinor } from "@/lib/utils";

/**
 * Customers (PRD section 80).
 *
 * **A churned customer stays on the list.** Deleting the row would make
 * retention unmeasurable while making the numbers look better, which is the
 * combination to be most suspicious of. The date and the reason are the most
 * informative part of the table.
 *
 * **Contracted and received are separate columns.** A signed annual contract
 * is a commitment; money received is money received. One column covering
 * both would report a year of hoped-for payments as takings.
 */

function when(value: string | null, locale: string): string {
  if (!value) return "—";
  return new Date(value).toLocaleDateString(locale, {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

function money(items: { currency: string; minor: number }[]): string {
  if (items.length === 0) return "—";
  return items.map((item) => formatMoneyMinor(item.minor, item.currency)).join(" + ");
}

function DealLine({ deal }: { deal: Deal }) {
  const t = useTranslations("customers");
  const tp = useTranslations("recordPayment");
  const [adding, setAdding] = React.useState(false);
  return (
    <li className="text-xs">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="text-fg-muted">
          {deal.name}
          <span className="text-fg-subtle"> · {deal.kind}</span>
          {deal.campaign_name ? (
            <span className="text-fg-subtle"> · {deal.campaign_name}</span>
          ) : null}
        </span>
        <span className="tabular text-fg">
          {formatMoneyMinor(deal.amount_minor, deal.currency)}
          <span className="text-fg-subtle">
            {" "}
            {t("contractedReceived", { received: money(deal.recognised) })}
          </span>
          {!adding ? (
            <Button
              variant="ghost"
              size="sm"
              className="ml-2"
              onClick={() => setAdding(true)}
            >
              {tp("open")}
            </Button>
          ) : null}
        </span>
      </div>
      {adding ? <RecordPayment deal={deal} onDone={() => setAdding(false)} /> : null}
    </li>
  );
}

export default function CustomersPage() {
  const t = useTranslations("customers");
  const locale = useLocale();
  const [status, setStatus] = React.useState<string>();
  const { customers, total, isLoading } = useCustomers(status);
  const { deals } = useDeals();
  const churn = useChurnCustomer();

  const byCustomer = new Map<string, Deal[]>();
  for (const deal of deals) {
    const existing = byCustomer.get(deal.customer_id) ?? [];
    existing.push(deal);
    byCustomer.set(deal.customer_id, existing);
  }

  const active = customers.filter((row) => row.is_active).length;
  const churned = customers.filter((row) => !row.is_active).length;

  return (
    <div className="mx-auto w-full max-w-4xl px-4 py-8">
      <header className="mb-5">
        <h1 className="text-2xl font-semibold tracking-tight text-fg">{t("title")}</h1>
        <p className="mt-1 text-sm text-fg-subtle">{t("subtitle")}</p>
      </header>

      <div className="mb-5 grid gap-3 sm:grid-cols-2">
        <StatTile label={t("active")} value={String(active)} hint={t("activeHint")} />
        <StatTile label={t("churned")} value={String(churned)} hint={t("churnedHint")} />
      </div>

      <div className="mb-4 flex flex-wrap gap-2">
        {[
          { label: t("all"), value: undefined },
          { label: t("active"), value: "active" },
          { label: t("churned"), value: "churned" },
        ].map((option) => (
          <button
            key={option.label}
            type="button"
            onClick={() => setStatus(option.value)}
            className={cn(
              "rounded-full border px-3 py-1 text-sm transition",
              status === option.value
                ? "border-accent bg-accent-subtle text-accent"
                : "border-border text-fg-muted hover:border-border-strong",
            )}
          >
            {option.label}
          </button>
        ))}
      </div>

      {isLoading ? (
        <div className="h-48 animate-pulse rounded-xl bg-bg-subtle" aria-busy />
      ) : total === 0 ? (
        <EmptyState title={t("emptyTitle")} description={t("emptyBody")} />
      ) : (
        <ul className="space-y-3">
          {customers.map((customer) => (
            <li key={customer.id}>
              <Card>
                <CardContent className="p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-fg">
                        {customer.company_name}
                      </p>
                      <p className="mt-0.5 text-xs text-fg-subtle">
                        {t("since", { date: when(customer.became_customer_on, locale) })}
                        {customer.churned_on
                          ? t("left", { date: when(customer.churned_on, locale) })
                          : ""}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <Badge tone={customer.is_active ? "positive" : "cold"}>
                        {customer.is_active ? (
                          <UserRoundCheck className="size-3" aria-hidden />
                        ) : (
                          <UserMinus className="size-3" aria-hidden />
                        )}
                        {customer.is_active ? t("active") : t("churned")}
                      </Badge>
                      {customer.is_active ? (
                        <Button
                          variant="ghost"
                          size="sm"
                          loading={churn.isPending}
                          onClick={() => {
                            const reason = window.prompt(t("whyLeft")) ?? "";
                            churn.mutate({ id: customer.id, reason });
                          }}
                        >
                          {t("markChurned")}
                        </Button>
                      ) : null}
                    </div>
                  </div>

                  {customer.churn_reason ? (
                    <p className="mt-2 text-xs text-fg-muted">
                      {t("reason", { reason: customer.churn_reason })}
                    </p>
                  ) : null}

                  {(byCustomer.get(customer.id) ?? []).length > 0 ? (
                    <ul className="mt-3 space-y-1 border-t border-border pt-3">
                      {(byCustomer.get(customer.id) ?? []).map((deal) => (
                        <DealLine key={deal.id} deal={deal} />
                      ))}
                    </ul>
                  ) : null}
                </CardContent>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
