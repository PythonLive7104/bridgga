"use client";

import { Button } from "@/components/ui/button";
import { useDiscoveryStatus, useRunDiscovery } from "@/lib/hooks/use-discovery";

/**
 * Search the connected data provider for companies matching the active ICP.
 *
 * When no provider is connected it says so rather than hiding: a customer who
 * sees an empty workspace and no way to fill it should be told why.
 */
export function FindProspects() {
  const status = useDiscoveryStatus().data;
  const run = useRunDiscovery();

  if (!status) return null;
  if (!status.available) {
    return (
      <p className="max-w-xs text-xs text-fg-subtle">
        No prospect data source is connected yet, so companies come from the lists you import.
      </p>
    );
  }

  const done = run.data;
  return (
    <div className="flex flex-col items-end gap-1">
      <Button onClick={() => run.mutate({})} loading={run.isPending}>
        Find prospects for my ICP
      </Button>
      {status.is_sample ? (
        <p className="text-xs text-signal-warm">Sample data: invented companies, not real ones.</p>
      ) : null}
      {run.error ? (
        <p role="alert" className="text-xs text-negative">
          {run.error.message}
        </p>
      ) : null}
      {done ? (
        <p className="text-xs text-fg-muted" aria-live="polite">
          {done.status === "failed"
            ? done.error_message
            : `${done.added} added, ${done.already_known} already known, ${done.rejected} rejected.`}
        </p>
      ) : null}
    </div>
  );
}
