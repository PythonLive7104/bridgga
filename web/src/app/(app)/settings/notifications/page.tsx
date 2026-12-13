"use client";

import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  useNotificationPreferences,
  useSavePreferences,
  type NotificationPreference,
} from "@/lib/hooks/use-notifications";

export default function NotificationSettingsPage() {
  const t = useTranslations("notificationSettings");
  const { preferences, isLoading, isError } = useNotificationPreferences();
  const save = useSavePreferences();
  const [draft, setDraft] = useState<NotificationPreference[]>([]);

  useEffect(() => setDraft(preferences), [preferences]);

  const kindLabel = (p: NotificationPreference) =>
    t.has(`kind.${p.kind}`) ? t(`kind.${p.kind}`) : p.label;

  const toggle = (kind: string, field: "in_app" | "email") =>
    setDraft((rows) =>
      rows.map((r) => (r.kind === kind ? { ...r, [field]: !r[field] } : r)),
    );

  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <header>
        <h1 className="text-xl font-semibold text-fg">{t("title")}</h1>
        <p className="text-sm text-fg-muted">{t("intro")}</p>
      </header>

      <Card className="p-0">
        {isLoading ? (
          <p className="p-4 text-sm text-fg-muted">{t("loading")}</p>
        ) : isError ? (
          <p className="p-4 text-sm text-negative">{t("loadFailed")}</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-xs text-fg-muted">
                <th className="px-4 py-2 font-medium">{t("tellMe")}</th>
                <th className="px-4 py-2 font-medium">{t("inApp")}</th>
                <th className="px-4 py-2 font-medium">{t("byEmail")}</th>
              </tr>
            </thead>
            <tbody>
              {draft.map((p) => (
                <tr key={p.kind} className="border-b border-border last:border-0">
                  <td className="px-4 py-3 text-fg">{kindLabel(p)}</td>
                  {(["in_app", "email"] as const).map((field) => (
                    <td key={field} className="px-4 py-3">
                      <input
                        type="checkbox"
                        checked={p[field]}
                        onChange={() => toggle(p.kind, field)}
                        aria-label={t(field === "in_app" ? "inAppAria" : "emailAria", {
                          label: kindLabel(p),
                        })}
                        className="size-4 accent-[var(--color-accent)]"
                      />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <div className="flex items-center gap-3">
        <Button onClick={() => save.mutate(draft)} disabled={save.isPending || isLoading}>
          {save.isPending ? t("saving") : t("save")}
        </Button>
        {save.isSuccess ? (
          <span className="text-sm text-fg-muted">{t("saved")}</span>
        ) : null}
        {save.isError ? (
          <span className="text-sm text-negative">{save.error.message}</span>
        ) : null}
      </div>

      <p className="text-xs text-fg-muted">{t("notOffered")}</p>
    </div>
  );
}
