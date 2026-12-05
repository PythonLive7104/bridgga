"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  useAddSuppression,
  useRemoveSuppression,
  useSuppressions,
} from "@/lib/hooks/use-suppressions";

const REASONS: Record<string, string> = {
  unsubscribed: "Unsubscribed",
  complained: "Marked as spam",
  bounced: "Address bounced",
  manual: "Added by hand",
  imported: "Imported",
  legal_request: "Legal or erasure request",
  reply_opt_out: "Asked to stop in a reply",
};

export default function SuppressionPage() {
  const [search, setSearch] = useState("");
  const { entries, isLoading, isError, hasMore } = useSuppressions(search);
  const add = useAddSuppression();
  const remove = useRemoveSuppression();
  const [address, setAddress] = useState("");

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <header>
        <h1 className="text-xl font-semibold text-fg">Opt-outs</h1>
        <p className="text-sm text-fg-muted">
          Addresses and domains we will never write to for this workspace. People who unsubscribe,
          complain, or ask to stop in a reply are added automatically.
        </p>
      </header>

      <Card className="space-y-2 p-4">
        <h2 className="font-medium text-fg">Add one by hand</h2>
        <div className="flex flex-wrap gap-2">
          <Input
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            placeholder="name@company.com, or company.com for the whole domain"
            className="min-w-64 flex-1"
            aria-label="Address or domain"
          />
          <Button
            disabled={!address.trim() || add.isPending}
            onClick={() =>
              add.mutate({ address: address.trim() }, { onSuccess: () => setAddress("") })
            }
          >
            Add
          </Button>
        </div>
        {add.isError ? <p className="text-sm text-negative">{add.error.message}</p> : null}
      </Card>

      <Input
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        placeholder="Search the list"
        aria-label="Search the opt-out list"
      />

      <Card className="p-0">
        {isLoading ? (
          <p className="p-4 text-sm text-fg-muted">Loading…</p>
        ) : isError ? (
          <p className="p-4 text-sm text-negative">Could not load the list.</p>
        ) : entries.length === 0 ? (
          <p className="p-4 text-sm text-fg-muted">
            {search ? "Nothing matches." : "Nobody has opted out yet."}
          </p>
        ) : (
          <ul className="divide-y divide-border text-sm">
            {entries.map((e) => (
              <li key={e.id} className="flex items-center justify-between gap-3 px-4 py-2">
                <span className="min-w-0">
                  <span className="block truncate text-fg">
                    {e.is_redacted ? "Erased on request" : e.value}
                  </span>
                  <span className="block text-xs text-fg-muted">
                    {REASONS[e.reason] ?? e.reason} · {new Date(e.suppressed_at).toLocaleDateString()}
                    {e.added_by ? ` · by ${e.added_by}` : ""}
                  </span>
                </span>
                {e.is_removable ? (
                  <button
                    type="button"
                    onClick={() => remove.mutate(e.id)}
                    className="text-xs text-negative hover:underline"
                  >
                    Remove
                  </button>
                ) : (
                  <span
                    className="text-xs text-fg-muted"
                    title="This records a person's own decision, so it cannot be removed."
                  >
                    Permanent
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
      {hasMore ? (
        <p className="text-xs text-fg-muted">Showing the first 100. Search to narrow it down.</p>
      ) : null}
      {remove.isError ? <p className="text-sm text-negative">{remove.error.message}</p> : null}
    </div>
  );
}
