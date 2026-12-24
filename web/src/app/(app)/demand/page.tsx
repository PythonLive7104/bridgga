"use client";

import { Check, Copy, ExternalLink, Loader2 } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import * as React from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  demandErrorMessage,
  useDemandSearches,
  useDemandStatus,
  useRunDemandSearch,
  type DemandLead,
  type DemandSearch,
} from "@/lib/hooks/use-demand";
import { useSession } from "@/lib/hooks/use-session";

/**
 * People and businesses showing a need now (paid plans).
 *
 * Every result links to the page it came from: the reader judges the source,
 * and the search provider requires its citations to be clickable. There is no
 * Send button: the reader writes to the person themselves.
 */
export default function DemandPage() {
  const t = useTranslations("demand");
  const { can } = useSession();
  const status = useDemandStatus();
  const searches = useDemandSearches();
  const run = useRunDemandSearch();
  const [kind, setKind] = React.useState<DemandSearch["kind"]>("customers");
  const [offer, setOffer] = React.useState("");
  const [place, setPlace] = React.useState("");

  const past = searches.data?.results ?? [];
  const searching = past.some((s) => s.status === "pending");
  const allowed = can("prospect.manage") && (status.data?.searches_left ?? 0) > 0;

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <header>
        <h1 className="text-xl font-semibold text-fg">{t("title")}</h1>
        <p className="text-sm text-fg-muted">{t("intro")}</p>
      </header>

      {status.data && !status.data.paid ? (
        <Card>
          <CardContent className="space-y-2 p-4 text-sm">
            <p className="text-fg">{t("paidOnly")}</p>
            <Link href="/billing" className="text-accent underline">
              {t("upgrade")}
            </Link>
          </CardContent>
        </Card>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            run.mutate({ kind, offer, place });
          }}
          className="space-y-3"
        >
          <fieldset className="flex flex-wrap gap-4 text-sm text-fg">
            <legend className="mb-1.5 font-medium">{t("looking")}</legend>
            {(["customers", "gigs"] as const).map((value) => (
              <label key={value} className="flex items-center gap-2">
                <input
                  type="radio"
                  name="kind"
                  checked={kind === value}
                  onChange={() => setKind(value)}
                />
                {t(value)}
              </label>
            ))}
          </fieldset>
          <label className="block space-y-1.5">
            <span className="text-sm font-medium text-fg">{t("offer")}</span>
            <textarea
              value={offer}
              onChange={(e) => setOffer(e.target.value)}
              rows={4}
              maxLength={1000}
              placeholder={t(kind === "gigs" ? "offerGigs" : "offerCustomers")}
              className="w-full rounded-[var(--radius-control)] border border-border bg-bg p-3 text-sm text-fg"
            />
          </label>
          <label className="block space-y-1.5">
            <span className="text-sm font-medium text-fg">{t("place")}</span>
            <Input
              value={place}
              onChange={(e) => setPlace(e.target.value)}
              maxLength={120}
              placeholder={t("placeHint")}
            />
          </label>
          <div className="flex flex-wrap items-center gap-3">
            <Button
              type="submit"
              loading={run.isPending}
              disabled={!allowed || searching || offer.trim().length < 20}
            >
              {t("search")}
            </Button>
            {status.data ? (
              <span className="text-xs text-fg-muted">
                {t("left", {
                  month: status.data.month_left,
                  limit: status.data.monthly_limit,
                  today: status.data.searches_left,
                })}
              </span>
            ) : null}
          </div>
          {run.isError ? (
            <p role="alert" className="text-sm text-negative">
              {demandErrorMessage(run.error)}
            </p>
          ) : null}
        </form>
      )}

      <div className="space-y-6" aria-live="polite">
        {past.map((search) => (
          <SearchResults key={search.id} search={search} />
        ))}
      </div>
    </div>
  );
}

function SearchResults({ search }: { search: DemandSearch }) {
  const t = useTranslations("demand");
  return (
    <section className="space-y-3">
      <h2 className="text-sm font-semibold text-fg">
        {t(search.kind)}: {search.offer.slice(0, 90)}
      </h2>
      {search.status === "pending" ? (
        <p className="flex items-center gap-2 text-sm text-fg-muted">
          <Loader2 aria-hidden className="size-4 animate-spin" />
          {t("searching")}
        </p>
      ) : null}
      {search.status === "failed" ? (
        <p className="text-sm text-negative">{search.error_message}</p>
      ) : null}
      {search.status === "completed" ? (
        <p className="text-xs text-fg-muted">
          {t("found", { count: search.results.length, dropped: search.dropped })}
        </p>
      ) : null}
      {search.results.map((lead) => (
        <LeadCard key={lead.url} lead={lead} kind={search.kind} />
      ))}
    </section>
  );
}

function LeadCard({ lead, kind }: { lead: DemandLead; kind: DemandSearch["kind"] }) {
  const t = useTranslations("demand");
  const [copied, setCopied] = React.useState(false);

  const copy = async () => {
    await navigator.clipboard.writeText(lead.message);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  };

  return (
    <Card>
      <CardContent className="space-y-2 p-4 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium text-fg">{lead.who}</span>
          <span className="text-fg-muted">{lead.place}</span>
          <Badge tone={lead.checked ? "positive" : "warm"}>
            {lead.checked ? t("checked") : t("unchecked")}
          </Badge>
        </div>
        <p className="text-fg">{lead.need}</p>
        <blockquote className="border-l-2 border-border pl-3 text-fg-muted">
          {lead.quote}
        </blockquote>
        <p className="text-xs text-fg-muted">
          {lead.date_posted ? t("posted", { date: lead.date_posted }) : t("noDate")}
          {lead.closing_date ? ` · ${t("closes", { date: lead.closing_date })}` : ""}
        </p>
        <a
          href={lead.url}
          target="_blank"
          rel="noopener noreferrer nofollow"
          className="inline-flex items-center gap-1 break-all text-accent underline"
        >
          {lead.url}
          <ExternalLink aria-hidden className="size-3 shrink-0" />
        </a>
        {lead.how_to_reach ? <p className="text-fg-muted">{lead.how_to_reach}</p> : null}
        {lead.message ? (
          <div className="space-y-2 border-t border-border pt-2">
            <p className="whitespace-pre-wrap text-fg">{lead.message}</p>
            <Button variant="ghost" size="sm" onClick={copy}>
              {copied ? (
                <Check aria-hidden className="size-4" />
              ) : (
                <Copy aria-hidden className="size-4" />
              )}
              {copied ? t("copied") : t("copy")}
            </Button>
          </div>
        ) : null}
        {kind === "gigs" ? (
          <Link href="/pitch" className="text-accent underline">
            {t("pitch")}
          </Link>
        ) : null}
      </CardContent>
    </Card>
  );
}
