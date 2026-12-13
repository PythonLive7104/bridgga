"use client";

import { useTranslations } from "next-intl";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  useImportFields,
  useImportJob,
  useStartImport,
  useUploadImport,
  type ImportJob,
} from "@/lib/hooks/use-imports";

const SUMMARY_KEYS = [
  "total_rows",
  "companies_created",
  "companies_updated",
  "people_created",
  "leads_created",
  "rows_skipped",
  "rows_failed",
];

export default function ImportPage() {
  const t = useTranslations("importPage");
  const fields = useImportFields().data ?? {};
  const upload = useUploadImport();
  const start = useStartImport();

  const [job, setJob] = useState<ImportJob | null>(null);
  // Field -> the column header it takes its value from.
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [running, setRunning] = useState<string | null>(null);
  const live = useImportJob(running);

  useEffect(() => {
    if (job) setMapping(job.column_mapping ?? {});
  }, [job]);

  const result = live.data;
  const finished =
    result && ["completed", "partial", "failed", "cancelled"].includes(result.status);
  const hasKey = ["company", "website", "email"].some((k) => mapping[k]);

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <header>
        <h1 className="text-xl font-semibold text-fg">{t("title")}</h1>
        <p className="text-sm text-fg-muted">
          {t("intro")}{" "}
          <Link href="/prospects" className="text-accent hover:underline">
            {t("back")}
          </Link>
        </p>
      </header>

      {!job ? (
        <Card className="space-y-3 p-4">
          <label className="block text-sm text-fg">
            {t("choose")}
            <input
              type="file"
              accept=".csv,.xlsx,.xls,text/csv"
              className="mt-2 block text-sm"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) upload.mutate(file, { onSuccess: setJob });
              }}
            />
          </label>
          {upload.isPending ? (
            <p className="text-sm text-fg-muted">{t("reading")}</p>
          ) : null}
          {upload.isError ? (
            <p className="text-sm text-negative">{upload.error.message}</p>
          ) : null}
          <p className="text-xs text-fg-muted">{t("lawful")}</p>
        </Card>
      ) : !running ? (
        <Card className="space-y-3 p-4">
          <h2 className="font-medium text-fg">{job.original_filename}</h2>
          <p className="text-sm text-fg-muted">{t("matched")}</p>
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-xs text-fg-muted">
                <th className="py-2 pr-3 font-medium">{t("field")}</th>
                <th className="py-2 pr-3 font-medium">{t("column")}</th>
                <th className="py-2 font-medium">{t("firstRow")}</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(fields).map(([field, serverLabel]) => {
                const label = t.has(`fields.${field}`)
                  ? t(`fields.${field}`)
                  : serverLabel;
                return (
                  <tr key={field} className="border-b border-border last:border-0">
                    <td className="py-2 pr-3 text-fg">{label}</td>
                    <td className="py-2 pr-3">
                      <select
                        aria-label={label}
                        value={mapping[field] ?? ""}
                        onChange={(e) => {
                          const next = { ...mapping };
                          if (e.target.value) next[field] = e.target.value;
                          else delete next[field];
                          setMapping(next);
                        }}
                        className="h-9 rounded-[var(--radius-control)] border border-border bg-bg px-2"
                      >
                        <option value="">{t("notInFile")}</option>
                        {job.detected_headers.map((h) => (
                          <option key={h} value={h}>
                            {h}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className="py-2 text-fg-muted">
                      {mapping[field] ? (job.sample_rows[0]?.[mapping[field]] ?? "") : ""}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {!hasKey ? <p className="text-sm text-negative">{t("needKey")}</p> : null}
          <div className="flex gap-2">
            <Button
              disabled={!hasKey || start.isPending}
              onClick={() =>
                start.mutate(
                  { id: job.id, mapping },
                  { onSuccess: (j) => setRunning(j.id) },
                )
              }
            >
              {job.sample_rows.length ? t("importThis") : t("import")}
            </Button>
            <Button variant="ghost" onClick={() => setJob(null)}>
              {t("different")}
            </Button>
          </div>
          {start.isError ? (
            <p className="text-sm text-negative">{start.error.message}</p>
          ) : null}
        </Card>
      ) : (
        <Card className="space-y-3 p-4">
          <h2 className="font-medium text-fg">
            {finished
              ? result?.status === "failed"
                ? t("failedTitle")
                : result?.status === "partial"
                  ? t("partial")
                  : t("finished")
              : t("importing")}
          </h2>
          {result ? (
            <ul className="grid gap-1 text-sm sm:grid-cols-2">
              {SUMMARY_KEYS.map((key) => (
                <li
                  key={key}
                  className="flex justify-between border-b border-border py-1"
                >
                  <span className="text-fg-muted">{t(`summary.${key}`)}</span>
                  <span className="text-fg">{result.summary?.[key] ?? 0}</span>
                </li>
              ))}
            </ul>
          ) : null}
          {result?.error_message ? (
            <p className="text-sm text-negative">{result.error_message}</p>
          ) : null}
          {finished ? (
            <div className="flex gap-2">
              <Link href="/prospects">
                <Button>{t("see")}</Button>
              </Link>
              <Button
                variant="ghost"
                onClick={() => {
                  setJob(null);
                  setRunning(null);
                }}
              >
                {t("another")}
              </Button>
            </div>
          ) : null}
        </Card>
      )}
    </div>
  );
}
