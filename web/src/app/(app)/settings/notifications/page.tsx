"use client";

import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  useNotificationPreferences,
  useSavePreferences,
  type NotificationPreference,
} from "@/lib/hooks/use-notifications";

export default function NotificationSettingsPage() {
  const { preferences, isLoading, isError } = useNotificationPreferences();
  const save = useSavePreferences();
  const [draft, setDraft] = useState<NotificationPreference[]>([]);

  useEffect(() => setDraft(preferences), [preferences]);

  const toggle = (kind: string, field: "in_app" | "email") =>
    setDraft((rows) => rows.map((r) => (r.kind === kind ? { ...r, [field]: !r[field] } : r)));

  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <header>
        <h1 className="text-xl font-semibold text-fg">Notifications</h1>
        <p className="text-sm text-fg-muted">
          Choose what you hear about, and where. These are your own settings; teammates choose
          for themselves.
        </p>
      </header>

      <Card className="p-0">
        {isLoading ? (
          <p className="p-4 text-sm text-fg-muted">Loading…</p>
        ) : isError ? (
          <p className="p-4 text-sm text-negative">Could not load your settings.</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-xs text-fg-muted">
                <th className="px-4 py-2 font-medium">Tell me when</th>
                <th className="px-4 py-2 font-medium">In the app</th>
                <th className="px-4 py-2 font-medium">By email</th>
              </tr>
            </thead>
            <tbody>
              {draft.map((p) => (
                <tr key={p.kind} className="border-b border-border last:border-0">
                  <td className="px-4 py-3 text-fg">{p.label}</td>
                  {(["in_app", "email"] as const).map((field) => (
                    <td key={field} className="px-4 py-3">
                      <input
                        type="checkbox"
                        checked={p[field]}
                        onChange={() => toggle(p.kind, field)}
                        aria-label={`${p.label}: ${field === "in_app" ? "in the app" : "by email"}`}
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
          {save.isPending ? "Saving…" : "Save"}
        </Button>
        {save.isSuccess ? <span className="text-sm text-fg-muted">Saved.</span> : null}
        {save.isError ? <span className="text-sm text-negative">{save.error.message}</span> : null}
      </div>

      <p className="text-xs text-fg-muted">
        Not offered yet: campaign completion and low credits. Neither can fire today: a campaign
        has no whole-campaign finish line, and credits are not consumed until billing exists.
      </p>
    </div>
  );
}
