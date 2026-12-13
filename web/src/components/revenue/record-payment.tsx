"use client";

import * as React from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { Deal } from "@/lib/api/types";
import { useRecordRevenue } from "@/lib/hooks/use-revenue";

type Kind = "payment" | "invoiced" | "refund";

const KINDS: { value: Kind; label: string }[] = [
  { value: "payment", label: "Money received" },
  { value: "invoiced", label: "Invoiced, not yet paid" },
  { value: "refund", label: "Refund" },
];

/**
 * Add one line to a deal's ledger.
 *
 * Typed as a plain positive figure and signed here: a refund is sent negative
 * because the server requires it, and the person never has to know that. An
 * invoice is offered separately because it is not money received and the
 * revenue report must not count it as such.
 *
 * Always in the deal's own currency. Money in a second currency against one
 * deal would never add up to anything, so the form does not offer it.
 */
export function RecordPayment({ deal, onDone }: { deal: Deal; onDone: () => void }) {
  const record = useRecordRevenue(deal.id);
  const [amount, setAmount] = React.useState("");
  const [kind, setKind] = React.useState<Kind>("payment");
  const [reference, setReference] = React.useState("");

  const value = Number(amount);
  const valid = amount.trim() !== "" && Number.isFinite(value) && value > 0;

  return (
    <form
      className="mt-2 flex flex-wrap items-end gap-2 rounded-md bg-bg-subtle p-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (!valid) return;
        const minor = Math.round(value * 100);
        record.mutate(
          {
            amount_minor: kind === "refund" ? -minor : minor,
            kind,
            reference: reference.trim() || undefined,
          },
          { onSuccess: onDone },
        );
      }}
    >
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`kind-${deal.id}`} className="text-sm font-medium text-fg">
          What happened
        </label>
        <select
          id={`kind-${deal.id}`}
          value={kind}
          onChange={(event) => setKind(event.target.value as Kind)}
          className="h-9 rounded-md border border-border bg-bg px-2 text-sm text-fg"
        >
          {KINDS.map((item) => (
            <option key={item.value} value={item.value}>
              {item.label}
            </option>
          ))}
        </select>
      </div>
      <div className="w-36">
        <Input
          label={`Amount (${deal.currency})`}
          inputMode="decimal"
          value={amount}
          onChange={(event) => setAmount(event.target.value)}
        />
      </div>
      <div className="w-44">
        <Input
          label="Reference (optional)"
          value={reference}
          onChange={(event) => setReference(event.target.value)}
          placeholder="Invoice or transfer no."
        />
      </div>
      <Button type="submit" size="sm" disabled={!valid} loading={record.isPending}>
        Save
      </Button>
      <Button type="button" size="sm" variant="ghost" onClick={onDone}>
        Cancel
      </Button>
      {record.isError ? (
        <p role="alert" className="w-full text-xs text-negative">
          {record.error.message}
        </p>
      ) : null}
    </form>
  );
}
