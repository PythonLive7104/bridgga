"use client";

import { UserMinus, UserRoundCheck } from "lucide-react";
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

function when(value: string | null): string {
  if (!value) return "—";
  return new Date(value).toLocaleDateString(undefined, {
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
            contracted · {money(deal.recognised)} received
          </span>
          {!adding ? (
            <Button
              variant="ghost"
              size="sm"
              className="ml-2"
              onClick={() => setAdding(true)}
            >
              Record payment
            </Button>
          ) : null}
        </span>
      </div>
      {adding ? <RecordPayment deal={deal} onDone={() => setAdding(false)} /> : null}
    </li>
  );
}

export default function CustomersPage() {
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
        <h1 className="text-2xl font-semibold tracking-tight text-fg">Customers</h1>
        <p className="mt-1 text-sm text-fg-subtle">
          Companies that have signed at least one deal. Churned ones stay on the list.
        </p>
      </header>

      <div className="mb-5 grid gap-3 sm:grid-cols-2">
        <StatTile label="Active" value={String(active)} hint="Still paying" />
        <StatTile
          label="Churned"
          value={String(churned)}
          hint="Kept, with the date and the reason — that is what makes retention measurable"
        />
      </div>

      <div className="mb-4 flex flex-wrap gap-2">
        {[
          { label: "All", value: undefined },
          { label: "Active", value: "active" },
          { label: "Churned", value: "churned" },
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
        <EmptyState
          title="No customers yet"
          description={
            "A company becomes a customer when a deal is signed against it — not when " +
            "it lands on the board. That is what keeps this list useful for retention."
          }
        />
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
                        Customer since {when(customer.became_customer_on)}
                        {customer.churned_on
                          ? ` · left ${when(customer.churned_on)}`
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
                        {customer.is_active ? "Active" : "Churned"}
                      </Badge>
                      {customer.is_active ? (
                        <Button
                          variant="ghost"
                          size="sm"
                          loading={churn.isPending}
                          onClick={() => {
                            const reason = window.prompt("Why did they leave?") ?? "";
                            churn.mutate({ id: customer.id, reason });
                          }}
                        >
                          Mark churned
                        </Button>
                      ) : null}
                    </div>
                  </div>

                  {customer.churn_reason ? (
                    <p className="mt-2 text-xs text-fg-muted">
                      Reason: {customer.churn_reason}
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
