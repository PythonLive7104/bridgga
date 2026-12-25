"use client";

import { Check } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Campaign } from "@/lib/api/types";
import { useApproveMessage, useMessagesToApprove } from "@/lib/hooks/use-campaigns";

/**
 * What the campaign says.
 *
 * Before launch, the messages as typed. After it, the ones written for each
 * person that are waiting to be read: under the default approval mode nothing
 * is sent until each is approved here.
 */
export function CampaignMessages({ campaign }: { campaign: Campaign }) {
  const t = useTranslations("campaignMessages");
  const launched = Boolean(campaign.launched_at);
  const waiting = useMessagesToApprove(launched ? campaign.id : undefined);
  const approve = useApproveMessage();
  const finished = campaign.status === "completed" || campaign.status === "stopped";

  if (launched && (finished || waiting.isLoading)) return null;

  return (
    <Card className="mt-4">
      <CardHeader>
        <CardTitle>
          {launched ? t("toApprove", { count: waiting.messages.length }) : t("written")}
        </CardTitle>
      </CardHeader>
      <CardContent className="pt-0">
        <ul className="space-y-3">
          {(launched ? waiting.messages : campaign.steps).map((message) => (
            <li
              key={message.id}
              className="rounded-lg border border-border bg-bg-subtle p-3"
            >
              {"to_address" in message ? (
                <p className="text-xs text-fg-subtle">
                  {t("to", { to: message.to_address })}
                </p>
              ) : null}
              <p className="mt-1 text-sm font-medium text-fg">{message.subject}</p>
              <p className="mt-1 whitespace-pre-wrap text-sm text-fg-muted">
                {message.body}
              </p>
              {"to_address" in message ? (
                <Button
                  size="sm"
                  className="mt-3"
                  onClick={() => approve.mutate(message.id)}
                  loading={approve.isPending && approve.variables === message.id}
                  disabled={approve.isPending}
                >
                  <Check className="size-4" aria-hidden />
                  {t("approve")}
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
        {launched && !waiting.messages.length ? (
          <p className="text-sm text-fg-subtle">{t("noneWaiting")}</p>
        ) : null}
        {approve.isError ? (
          <p role="alert" className="mt-3 text-sm text-negative">
            {approve.error.message}
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}
