"use client";

import { AlertCircle, HelpCircle, Info, TrendingUp } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { RecordDeal } from "@/components/revenue/record-deal";
import { StatTile } from "@/components/ui/stat-tile";
import type { CampaignRevenue, Money } from "@/lib/api/types";
import { useDealsAwaiting, useRevenueReport } from "@/lib/hooks/use-revenue";
import { cn, formatMoneyMinor } from "@/lib/utils";

/**
 * Revenue attribution (PRD section 46).
 *
 * Section 46 names one question this screen has to answer: *which campaigns
 * are generating money?* Four things stop the answer from flattering.
 *
 * **Recognised leads, booked follows.** Money that actually moved is the
 * headline. Signed contract value sits beside it, labelled, because a year
 * of contracted subscription payments is not this month's takings and a
 * screen that adds them is lying in the most believable direction.
 *
 * **Unattributed revenue is a row.** Deals whose chain back to a campaign is
 * broken get their own line with their own total. A per-campaign table that
 * quietly summed to less than the total would imply the campaigns produced
 * all of it.
 *
 * **The attribution model is printed.** First touch, named, so nobody reads
 * the table as multi-touch.
 *
 * **Cost carries its caveat everywhere it appears.** The platform sees its
 * own AI spend and nothing else — no salaries, no advertising. So the
 * figures are "platform spend per customer" and "return on platform spend",
 * never CAC and ROI, and the exclusion list travels with them.
 */

function money(items: Money[]): string {
  if (items.length === 0) return "—";
  return items.map((item) => formatMoneyMinor(item.minor, item.currency)).join(" + ");
}

function Row({ row, muted }: { row: CampaignRevenue; muted?: boolean }) {
  const t = useTranslations("revenue");
  return (
    <tr className={cn("border-b border-border last:border-0", muted && "bg-bg-subtle")}>
      <td className="px-4 py-3">
        <p
          className={cn(
            "text-sm",
            muted ? "text-fg-muted italic" : "font-medium text-fg",
          )}
        >
          {row.campaign_name}
        </p>
        <p className="text-xs text-fg-subtle">
          {t("dealCount", { deals: row.deals, customers: row.customers })}
        </p>
      </td>
      <td className="tabular px-4 py-3 text-right text-sm font-medium text-fg">
        {money(row.recognised)}
      </td>
      <td className="tabular px-4 py-3 text-right text-sm text-fg-muted">
        {money(row.booked)}
      </td>
    </tr>
  );
}

export default function RevenuePage() {
  const t = useTranslations("revenue");
  const report = useRevenueReport();
  const awaiting = useDealsAwaiting();

  if (report.isLoading) {
    return (
      <div className="mx-auto w-full max-w-5xl px-4 py-8">
        <div className="h-72 animate-pulse rounded-xl bg-bg-subtle" aria-busy />
      </div>
    );
  }

  if (report.isError || !report.data) {
    return (
      <div className="mx-auto w-full max-w-5xl px-4 py-8">
        <p className="text-sm text-negative">{t("loadFailed")}</p>
      </div>
    );
  }

  const data = report.data;
  const owed = awaiting.data ?? [];
  const hasAnything = data.campaigns.length > 0 || data.unattributed.deals > 0;
  const ratios = Object.entries(data.cost.return_on_platform_spend);

  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-8">
      <header className="mb-5">
        <h1 className="text-2xl font-semibold tracking-tight text-fg">{t("title")}</h1>
        <p className="mt-1 text-sm text-fg-subtle">{t("subtitle")}</p>
      </header>

      <div className="mb-5 grid gap-3 sm:grid-cols-3">
        {/* Money that moved leads. Contract value follows, labelled. */}
        <StatTile
          label={t("received")}
          value={money(data.totals.recognised)}
          hint={t("receivedHint")}
        />
        <StatTile
          label={t("contracted")}
          value={money(data.totals.booked)}
          hint={t("contractedHint")}
        />
        <StatTile
          label={t("customers")}
          value={String(data.customers.active)}
          hint={
            data.customers.churned > 0
              ? t("churnedHint", { count: data.customers.churned })
              : t("customersHint")
          }
        />
      </div>

      {owed.length > 0 ? (
        <Card className="mb-5 border-signal-warm/40">
          <CardContent className="p-4 text-sm">
            <p className="flex items-start gap-2 text-fg">
              <AlertCircle
                className="mt-0.5 size-4 shrink-0 text-signal-warm"
                aria-hidden
              />
              <span>
                {t(owed.length === 1 ? "owedOne" : "owedMany", { count: owed.length })}
              </span>
            </p>
            <ul className="mt-3 divide-y divide-border">
              {owed.map((opportunity) => (
                <li key={opportunity.id} className="py-3">
                  <p className="mb-2 font-medium text-fg">
                    {opportunity.company_name}
                    <span className="ml-2 font-normal text-fg-subtle">
                      {opportunity.title}
                    </span>
                  </p>
                  <RecordDeal opportunity={opportunity} />
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      ) : null}

      {!hasAnything ? (
        <EmptyState title={t("noDealsTitle")} description={t("noDealsBody")} />
      ) : (
        <Card className="mb-5">
          <CardHeader className="flex-row items-start justify-between gap-3">
            <div>
              <CardTitle>{t("byCampaign")}</CardTitle>
              {/* Printed, not implied. */}
              <p className="mt-1 text-xs text-fg-subtle">{data.model}</p>
            </div>
          </CardHeader>
          <CardContent className="p-0">
            <table className="w-full">
              <thead>
                <tr className="border-b border-border text-left text-xs text-fg-subtle">
                  <th className="px-4 py-2.5 font-medium">{t("campaign")}</th>
                  <th className="px-4 py-2.5 text-right font-medium">
                    {t("receivedCol")}
                  </th>
                  <th className="px-4 py-2.5 text-right font-medium">
                    {t("contractedCol")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.campaigns.map((row) => (
                  <Row key={row.campaign_id} row={row} />
                ))}
                {/* A row, never a silence. A table that summed to less than
                    the total without saying so would imply the campaigns
                    produced all of it. */}
                {data.unattributed.deals > 0 ? (
                  <Row row={data.unattributed} muted />
                ) : null}
              </tbody>
            </table>

            {!data.accounts_for_everything ? (
              <p className="flex items-start gap-2 border-t border-border px-4 py-3 text-xs text-fg-subtle">
                <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                {t("notAllReaches")}
              </p>
            ) : null}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            {t("cost")}
            <Badge tone="neutral">
              <HelpCircle className="size-3" aria-hidden />
              {t("notCac")}
            </Badge>
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-4 pt-0">
          {/* The caveat is not a footnote. It is the first thing under the
              heading, because these are the two numbers most likely to be
              repeated to somebody else. */}
          <p className="flex items-start gap-2 rounded-lg border border-border bg-bg-subtle p-3 text-sm text-fg-muted">
            <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
            {data.cost.basis.caveat}
          </p>

          <dl className="grid gap-4 sm:grid-cols-3">
            <div>
              <dt className="text-xs font-medium uppercase tracking-wider text-fg-subtle">
                {t("platformSpend")}
              </dt>
              <dd className="tabular mt-1 text-xl font-semibold text-fg">
                {money(data.cost.platform_spend)}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase tracking-wider text-fg-subtle">
                {t("perCustomer")}
              </dt>
              <dd className="tabular mt-1 text-xl font-semibold text-fg">
                {data.cost.spend_per_customer.length > 0
                  ? money(data.cost.spend_per_customer)
                  : // Dividing by zero customers is undefined, and showing
                    // the whole spend as the cost of acquiring nobody is a
                    // number that means nothing.
                    t("noCustomersYet")}
              </dd>
            </div>
            <div>
              <dt className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-wider text-fg-subtle">
                <TrendingUp className="size-3" aria-hidden />
                {t("returnOnIt")}
              </dt>
              <dd className="tabular mt-1 text-xl font-semibold text-fg">
                {ratios.length > 0
                  ? ratios.map(([code, value]) => `${value}× (${code})`).join(", ")
                  : t("nothingToDivide")}
              </dd>
            </div>
          </dl>

          <div>
            <p className="text-xs font-medium text-fg-muted">{t("excludes")}</p>
            <ul className="mt-1 list-inside list-disc text-xs text-fg-subtle">
              {data.cost.basis.excludes.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
