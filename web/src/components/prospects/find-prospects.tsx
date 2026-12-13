"use client";

import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { useDiscoveryStatus, useRunDiscovery } from "@/lib/hooks/use-discovery";

/**
 * Search the connected data provider for companies matching the active ICP.
 *
 * When no provider is connected it says so rather than hiding: a customer who
 * sees an empty workspace and no way to fill it should be told why.
 */
export function FindProspects() {
  const t = useTranslations("find");
  const status = useDiscoveryStatus().data;
  const run = useRunDiscovery();

  if (!status) return null;
  if (!status.available) {
    return <p className="max-w-xs text-xs text-fg-subtle">{t("none")}</p>;
  }

  const done = run.data;
  return (
    <div className="flex flex-col items-end gap-1">
      <Button onClick={() => run.mutate({})} loading={run.isPending}>
        {t("run")}
      </Button>
      {status.is_sample ? (
        <p className="text-xs text-signal-warm">{t("sample")}</p>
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
            : t("result", {
                added: done.added,
                known: done.already_known,
                rejected: done.rejected,
              })}
        </p>
      ) : null}
    </div>
  );
}
