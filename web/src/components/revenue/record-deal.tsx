"use client";

import { useTranslations } from "next-intl";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { Opportunity } from "@/lib/api/types";
import { CURRENCIES } from "@/lib/currencies";
import { useSignDeal } from "@/lib/hooks/use-revenue";
import { useSession } from "@/lib/hooks/use-session";

/**
 * Record the agreed amount for a won opportunity.
 *
 * The currency starts as the opportunity's own, then the workspace's, and is
 * always shown: an amount with no currency is not an amount (ADR 0005). The
 * figure is typed in major units and sent as minor units, which is the only
 * conversion this screen makes.
 */
export function RecordDeal({ opportunity }: { opportunity: Opportunity }) {
  const t = useTranslations("recordDeal");
  const { organization } = useSession();
  const sign = useSignDeal();

  const known = new Set(CURRENCIES.map((item) => item.code));
  const start = [opportunity.currency, organization?.default_currency, "USD"].find(
    (code): code is string => !!code && known.has(code),
  );

  const [amount, setAmount] = React.useState(
    opportunity.value_minor ? String(opportunity.value_minor / 100) : "",
  );
  const [currency, setCurrency] = React.useState(start ?? "USD");

  const value = Number(amount);
  const valid = amount.trim() !== "" && Number.isFinite(value) && value > 0;

  return (
    <form
      className="flex flex-wrap items-end gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (!valid) return;
        sign.mutate({
          opportunity: opportunity.id,
          amount_minor: Math.round(value * 100),
          currency,
        });
      }}
    >
      <div className="w-36">
        <Input
          label={t("amount")}
          inputMode="decimal"
          value={amount}
          onChange={(event) => setAmount(event.target.value)}
          placeholder="400000"
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`cur-${opportunity.id}`} className="text-sm font-medium text-fg">
          {t("currency")}
        </label>
        <select
          id={`cur-${opportunity.id}`}
          value={currency}
          onChange={(event) => setCurrency(event.target.value)}
          className="h-9 rounded-md border border-border bg-bg px-2 text-sm text-fg"
        >
          {CURRENCIES.map((item) => (
            <option key={item.code} value={item.code}>
              {item.code} · {item.name}
            </option>
          ))}
        </select>
      </div>
      <Button type="submit" size="sm" disabled={!valid} loading={sign.isPending}>
        {t("submit")}
      </Button>
      {sign.isError ? (
        <p role="alert" className="w-full text-xs text-negative">
          {sign.error.message}
        </p>
      ) : null}
    </form>
  );
}
