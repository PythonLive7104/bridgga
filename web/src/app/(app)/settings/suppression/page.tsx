"use client";

import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  useAddSuppression,
  useRemoveSuppression,
  useSuppressions,
} from "@/lib/hooks/use-suppressions";

export default function SuppressionPage() {
  const t = useTranslations("suppression");
  const locale = useLocale();
  const [search, setSearch] = useState("");
  const { entries, isLoading, isError, hasMore } = useSuppressions(search);
  const add = useAddSuppression();
  const remove = useRemoveSuppression();
  const [address, setAddress] = useState("");

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <header>
        <h1 className="text-xl font-semibold text-fg">{t("title")}</h1>
        <p className="text-sm text-fg-muted">{t("intro")}</p>
      </header>

      <Card className="space-y-2 p-4">
        <h2 className="font-medium text-fg">{t("addTitle")}</h2>
        <div className="flex flex-wrap gap-2">
          <Input
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            placeholder={t("placeholder")}
            className="min-w-64 flex-1"
            aria-label={t("addressAria")}
          />
          <Button
            disabled={!address.trim() || add.isPending}
            onClick={() =>
              add.mutate({ address: address.trim() }, { onSuccess: () => setAddress("") })
            }
          >
            {t("add")}
          </Button>
        </div>
        {add.isError ? (
          <p className="text-sm text-negative">{add.error.message}</p>
        ) : null}
      </Card>

      <Input
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        placeholder={t("searchPlaceholder")}
        aria-label={t("searchAria")}
      />

      <Card className="p-0">
        {isLoading ? (
          <p className="p-4 text-sm text-fg-muted">{t("loading")}</p>
        ) : isError ? (
          <p className="p-4 text-sm text-negative">{t("loadFailed")}</p>
        ) : entries.length === 0 ? (
          <p className="p-4 text-sm text-fg-muted">{search ? t("noMatch") : t("none")}</p>
        ) : (
          <ul className="divide-y divide-border text-sm">
            {entries.map((e) => (
              <li
                key={e.id}
                className="flex items-center justify-between gap-3 px-4 py-2"
              >
                <span className="min-w-0">
                  <span className="block truncate text-fg">
                    {e.is_redacted ? t("erased") : e.value}
                  </span>
                  <span className="block text-xs text-fg-muted">
                    {t.has(`reason.${e.reason}`) ? t(`reason.${e.reason}`) : e.reason} ·{" "}
                    {new Date(e.suppressed_at).toLocaleDateString(locale)}
                    {e.added_by ? t("by", { who: e.added_by }) : ""}
                  </span>
                </span>
                {e.is_removable ? (
                  <button
                    type="button"
                    onClick={() => remove.mutate(e.id)}
                    className="text-xs text-negative hover:underline"
                  >
                    {t("remove")}
                  </button>
                ) : (
                  <span className="text-xs text-fg-muted" title={t("permanentTitle")}>
                    {t("permanent")}
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
      {hasMore ? <p className="text-xs text-fg-muted">{t("showingFirst")}</p> : null}
      {remove.isError ? (
        <p className="text-sm text-negative">{remove.error.message}</p>
      ) : null}
    </div>
  );
}
