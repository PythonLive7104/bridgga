"use client";

import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { useMailboxOAuth, useStartMailboxOAuth } from "@/lib/hooks/use-mailbox-oauth";

const NAMES: Record<string, string> = { gmail: "Gmail", microsoft: "Microsoft 365" };

/**
 * Sign in to Gmail or Microsoft 365 instead of pasting a password.
 *
 * Offered only for the providers this deployment has an app for. Where it has
 * none the card says so and names the SMTP route that works today, rather
 * than leaving a gap in the list.
 */
export function OAuthConnect() {
  const t = useTranslations("oauthConnect");
  const available = useMailboxOAuth().data;
  const start = useStartMailboxOAuth();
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

  return (
    <Card>
      <CardContent className="space-y-3 p-4 text-xs text-fg-subtle">
        <p className="font-medium text-fg-muted">{t("title")}</p>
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
        {providers.length === 0 ? (
          <p>{t("notSetUp")}</p>
        ) : (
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
        )}
        {start.error ? (
          <p role="alert" className="text-negative">
            {start.error.message}
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}
