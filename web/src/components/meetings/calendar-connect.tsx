"use client";

import { CalendarCheck } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { useMailboxOAuth, useStartMailboxOAuth } from "@/lib/hooks/use-mailbox-oauth";

const NAMES: Record<string, string> = {
  google: "Google Calendar",
  microsoft: "Microsoft Calendar",
};

/**
 * Sign in to a calendar so booking times are checked against it.
 *
 * Only busy periods are read. The card says so, because "connect your
 * calendar" is a request people are right to hesitate over. Rendered only for
 * providers this deployment has an app for; the "not connectable yet" card
 * covers the rest.
 */
export function CalendarConnect() {
  const t = useTranslations("calendarConnect");
  const available = useMailboxOAuth("calendar").data;
  const start = useStartMailboxOAuth("calendar");
  const [outcome, setOutcome] = useState<{ kind: string; message: string } | null>(null);

  // The callback redirects back here with ?oauth=connected|error&message=…
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const kind = params.get("oauth");
    if (kind) {
      setOutcome({ kind, message: params.get("message") ?? "" });
      window.history.replaceState(null, "", window.location.pathname);
    }
  }, []);

  const providers = Object.keys(NAMES).filter((key) => available?.[key]);
  if (providers.length === 0 && !outcome) return null;

  return (
    <Card>
      <CardContent className="space-y-3 p-4 text-xs text-fg-subtle">
        <p className="flex items-center gap-1.5 font-medium text-fg-muted">
          <CalendarCheck className="size-3.5" aria-hidden />
          {t("title")}
        </p>
        {outcome ? (
          <p
            role={outcome.kind === "error" ? "alert" : "status"}
            className={outcome.kind === "error" ? "text-negative" : "text-positive"}
          >
            {outcome.kind === "error"
              ? t("couldNot", { message: outcome.message })
              : t("connected", { message: outcome.message })}
          </p>
        ) : null}
        {providers.length > 0 ? (
          <>
            <p>{t("readOnly")}</p>
            <div className="flex flex-wrap gap-2">
              {providers.map((key) => (
                <Button
                  key={key}
                  variant="secondary"
                  loading={start.isPending}
                  onClick={() => start.mutate(key)}
                >
                  {t("connect", { name: NAMES[key] ?? key })}
                </Button>
              ))}
            </div>
          </>
        ) : null}
        {start.error ? (
          <p role="alert" className="text-negative">
            {start.error.message}
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}
