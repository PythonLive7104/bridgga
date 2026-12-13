"use client";

import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  useCancelDeletion,
  useDeleteAccount,
  useDeletion,
  useExports,
  useRequestExport,
  useScheduleDeletion,
} from "@/lib/hooks/use-data-rights";
import { useSession } from "@/lib/hooks/use-session";

function size(bytes: number) {
  return bytes > 1_048_576
    ? `${(bytes / 1_048_576).toFixed(1)} MB`
    : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

export default function YourDataPage() {
  const t = useTranslations("yourData");
  const locale = useLocale();
  const { me, organization, role } = useSession();
  const isOwner = role === "owner";

  const { exports, notIncluded, isLoading } = useExports();
  const requestExport = useRequestExport();
  const { data: deletion } = useDeletion();
  const schedule = useScheduleDeletion();
  const cancel = useCancelDeletion();
  const closeAccount = useDeleteAccount();

  const [orgName, setOrgName] = useState("");
  const [email, setEmail] = useState("");
  const building = exports.some((e) => e.status === "queued" || e.status === "running");

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <header>
        <h1 className="text-xl font-semibold text-fg">{t("title")}</h1>
        <p className="text-sm text-fg-muted">{t("intro")}</p>
      </header>

      <Card className="space-y-3 p-4">
        <h2 className="font-medium text-fg">{t("exportTitle")}</h2>
        <p className="text-sm text-fg-muted">{t("exportBody")}</p>
        <Button
          onClick={() => requestExport.mutate()}
          disabled={building || requestExport.isPending}
        >
          {building ? t("preparing") : t("request")}
        </Button>
        {requestExport.isError ? (
          <p className="text-sm text-negative">{requestExport.error.message}</p>
        ) : null}

        {isLoading ? null : exports.length === 0 ? (
          <p className="text-sm text-fg-muted">{t("noExports")}</p>
        ) : (
          <ul className="divide-y divide-border text-sm">
            {exports.map((e) => (
              <li key={e.id} className="flex items-center justify-between gap-3 py-2">
                <span>
                  {new Date(e.created_at).toLocaleString(locale)}{" "}
                  <span className="text-fg-muted">
                    ·{" "}
                    {t.has(`exportStatus.${e.status}`)
                      ? t(`exportStatus.${e.status}`)
                      : e.status}
                    {e.status === "ready" ? ` · ${size(e.size_bytes)}` : ""}
                    {e.status === "failed" ? t("failedRetry") : ""}
                  </span>
                </span>
                {e.downloadable ? (
                  <a
                    className="text-accent hover:underline"
                    href={`/api/v1/data/exports/${e.id}/download`}
                  >
                    {t("download")}
                  </a>
                ) : null}
              </li>
            ))}
          </ul>
        )}

        {Object.keys(notIncluded).length > 0 ? (
          <details className="text-sm text-fg-muted">
            <summary className="cursor-pointer">{t("notIncluded")}</summary>
            <ul className="mt-2 list-disc space-y-1 pl-5">
              {Object.entries(notIncluded).map(([k, why]) => (
                <li key={k}>
                  <span className="text-fg">{k}</span>: {why}
                </li>
              ))}
            </ul>
          </details>
        ) : null}
      </Card>

      <Card className="space-y-3 p-4">
        <h2 className="font-medium text-fg">{t("deleteTitle")}</h2>
        {deletion?.scheduled ? (
          <>
            <p className="text-sm text-negative">
              {t("scheduledFor", {
                date: deletion.execute_after
                  ? new Date(deletion.execute_after).toLocaleDateString(locale)
                  : t("soon"),
                name: organization?.name ?? "",
              })}
            </p>
            {isOwner ? (
              <Button
                variant="secondary"
                onClick={() => cancel.mutate()}
                disabled={cancel.isPending}
              >
                {t("cancelDeletion")}
              </Button>
            ) : (
              <p className="text-sm text-fg-muted">{t("onlyOwnerCancel")}</p>
            )}
          </>
        ) : isOwner ? (
          <>
            <p className="text-sm text-fg-muted">{t("graceBody")}</p>
            <label className="block text-sm text-fg">
              {t.rich("typeName", {
                name: organization?.name ?? "",
                b: (chunks) => <strong>{chunks}</strong>,
              })}
              <Input
                value={orgName}
                onChange={(e) => setOrgName(e.target.value)}
                className="mt-1"
              />
            </label>
            <Button
              variant="danger"
              onClick={() => schedule.mutate(orgName)}
              disabled={orgName !== organization?.name || schedule.isPending}
            >
              {t("scheduleDeletion")}
            </Button>
            {schedule.isError ? (
              <p className="text-sm text-negative">{schedule.error.message}</p>
            ) : null}
          </>
        ) : (
          <p className="text-sm text-fg-muted">{t("onlyOwnerDelete")}</p>
        )}
      </Card>

      <Card className="space-y-3 p-4">
        <h2 className="font-medium text-fg">{t("closeTitle")}</h2>
        <p className="text-sm text-fg-muted">{t("closeBody")}</p>
        <label className="block text-sm text-fg">
          {t("typeEmail", { email: me?.user.email ?? "" })}
          <Input
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="mt-1"
          />
        </label>
        <Button
          variant="danger"
          onClick={() =>
            closeAccount.mutate(email, { onSuccess: () => (window.location.href = "/") })
          }
          disabled={
            email.toLowerCase() !== me?.user.email.toLowerCase() || closeAccount.isPending
          }
        >
          {t("closeLogin")}
        </Button>
        {closeAccount.isError ? (
          <p className="text-sm text-negative">{closeAccount.error.message}</p>
        ) : null}
      </Card>
    </div>
  );
}
