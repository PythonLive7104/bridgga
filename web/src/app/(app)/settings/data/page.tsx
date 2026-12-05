"use client";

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
  return bytes > 1_048_576 ? `${(bytes / 1_048_576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

export default function YourDataPage() {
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
        <h1 className="text-xl font-semibold text-fg">Your data</h1>
        <p className="text-sm text-fg-muted">Take a copy of everything, or have it removed.</p>
      </header>

      <Card className="space-y-3 p-4">
        <h2 className="font-medium text-fg">Export</h2>
        <p className="text-sm text-fg-muted">
          A ZIP of your prospects, campaigns, conversations, deals, customers and revenue, as
          JSON. Passwords and keys are never included. Each copy is kept for 7 days.
        </p>
        <Button onClick={() => requestExport.mutate()} disabled={building || requestExport.isPending}>
          {building ? "Preparing…" : "Request an export"}
        </Button>
        {requestExport.isError ? (
          <p className="text-sm text-negative">{requestExport.error.message}</p>
        ) : null}

        {isLoading ? null : exports.length === 0 ? (
          <p className="text-sm text-fg-muted">No exports yet.</p>
        ) : (
          <ul className="divide-y divide-border text-sm">
            {exports.map((e) => (
              <li key={e.id} className="flex items-center justify-between gap-3 py-2">
                <span>
                  {new Date(e.created_at).toLocaleString()}{" "}
                  <span className="text-fg-muted">
                    · {e.status}
                    {e.status === "ready" ? ` · ${size(e.size_bytes)}` : ""}
                    {e.status === "failed" ? " · something went wrong, try again" : ""}
                  </span>
                </span>
                {e.downloadable ? (
                  <a
                    className="text-accent hover:underline"
                    href={`/api/v1/data/exports/${e.id}/download`}
                  >
                    Download
                  </a>
                ) : null}
              </li>
            ))}
          </ul>
        )}

        {Object.keys(notIncluded).length > 0 ? (
          <details className="text-sm text-fg-muted">
            <summary className="cursor-pointer">What is not in the export, and why</summary>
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
        <h2 className="font-medium text-fg">Delete this workspace</h2>
        {deletion?.scheduled ? (
          <>
            <p className="text-sm text-negative">
              Deletion is scheduled for{" "}
              {deletion.execute_after ? new Date(deletion.execute_after).toLocaleDateString() : "soon"}.
              Everything in {organization?.name} will be removed permanently.
            </p>
            {isOwner ? (
              <Button variant="secondary" onClick={() => cancel.mutate()} disabled={cancel.isPending}>
                Cancel the deletion
              </Button>
            ) : (
              <p className="text-sm text-fg-muted">Only the owner can cancel it.</p>
            )}
          </>
        ) : isOwner ? (
          <>
            <p className="text-sm text-fg-muted">
              Everything is removed after a 14 day grace period, and you can cancel any time
              before then. Stored mailbox passwords are wiped straight away at the end of it.
              We keep a receipt (the name, the dates and counts, no content). Export first if
              you want a copy.
            </p>
            <label className="block text-sm text-fg">
              Type <strong>{organization?.name}</strong> to confirm
              <Input value={orgName} onChange={(e) => setOrgName(e.target.value)} className="mt-1" />
            </label>
            <Button
              variant="danger"
              onClick={() => schedule.mutate(orgName)}
              disabled={orgName !== organization?.name || schedule.isPending}
            >
              Schedule deletion
            </Button>
            {schedule.isError ? <p className="text-sm text-negative">{schedule.error.message}</p> : null}
          </>
        ) : (
          <p className="text-sm text-fg-muted">Only the workspace owner can delete it.</p>
        )}
      </Card>

      <Card className="space-y-3 p-4">
        <h2 className="font-medium text-fg">Close my login</h2>
        <p className="text-sm text-fg-muted">
          Removes you from every workspace and erases your name and email. Right away, and it
          cannot be undone. If you are the only owner of a workspace, hand it over or delete
          it first.
        </p>
        <label className="block text-sm text-fg">
          Type your email ({me?.user.email}) to confirm
          <Input value={email} onChange={(e) => setEmail(e.target.value)} className="mt-1" />
        </label>
        <Button
          variant="danger"
          onClick={() =>
            closeAccount.mutate(email, { onSuccess: () => (window.location.href = "/") })
          }
          disabled={email.toLowerCase() !== me?.user.email.toLowerCase() || closeAccount.isPending}
        >
          Close my login
        </Button>
        {closeAccount.isError ? (
          <p className="text-sm text-negative">{closeAccount.error.message}</p>
        ) : null}
      </Card>
    </div>
  );
}
