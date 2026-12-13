"use client";

import {
  AlertTriangle,
  ArrowRight,
  Check,
  Globe2,
  Loader2,
  Sparkles,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";

import { SellerKindToggle } from "@/components/intelligence/seller-details";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import type { CompanyProfile, ICP, MarketRecommendation } from "@/lib/api/types";
import { countryName } from "@/lib/country";
import { useCompanyProfile } from "@/lib/hooks/use-company-profile";
import { useICPs } from "@/lib/hooks/use-icp";
import { useMarkets } from "@/lib/hooks/use-markets";
import { cn } from "@/lib/utils";

/**
 * The five onboarding steps that exist today (PRD section 25, steps 1-5).
 *
 * Steps 6 to 9 — channels, prospects, campaign, launch — need mailboxes and
 * campaigns, which are Phase 3.
 *
 * Two things run through all of them.
 *
 * **Nothing is spent without a click.** Analysis crawls several pages and
 * makes an advanced-tier model call; the ICP and the market ranking are model
 * calls too. Each is a button with the reason beside it, never something that
 * happens because a screen loaded. It is the customer's money and their
 * first impression of what this product does with it.
 *
 * **Every step can be skipped.** A wizard that will not let go is one people
 * learn to dread, and the work survives: the profile, the ICP and the markets
 * are all editable later from their own pages.
 */

export function StepShell({
  title,
  description,
  children,
  footer,
}: {
  title: string;
  description: string;
  children?: React.ReactNode;
  footer?: React.ReactNode;
}) {
  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight text-fg">{title}</h1>
        <p className="mt-1 text-sm text-fg-muted">{description}</p>
      </header>
      {children}
      {footer ? <div className="flex flex-wrap items-center gap-3">{footer}</div> : null}
    </div>
  );
}

/* --------------------------------------------------------------- analysis */

export function AnalysisStep({ onSkip }: { onSkip: () => void }) {
  const t = useTranslations("onboarding.analysis");
  const { profile, isAnalyzing, analyze } = useCompanyProfile();
  const failed = profile?.status === "failed";

  return (
    <StepShell title={t("title")} description={t("description")}>
      <div className="space-y-2">
        <p className="text-sm font-medium text-fg">{t("sellingAs")}</p>
        <SellerKindToggle />
        {profile?.seller_kind === "freelancer" ? (
          <p className="text-xs text-fg-muted">{t("freelancerNote")}</p>
        ) : null}
      </div>

      <Card>
        <CardContent className="space-y-3 p-5">
          <p className="flex items-center gap-2 text-sm text-fg">
            <Globe2 aria-hidden className="size-4 text-accent" />
            {profile?.website || t("noWebsite")}
          </p>

          {isAnalyzing ? (
            <p className="flex items-center gap-2 text-sm text-fg-muted">
              <Loader2 aria-hidden className="size-4 animate-spin" />
              {t("reading")}
            </p>
          ) : null}

          {failed ? (
            <p className="flex items-start gap-2 text-sm text-signal-warm">
              <AlertTriangle aria-hidden className="mt-0.5 size-4 shrink-0" />
              {/* The reason, not a generic failure: a refused fetch and an
                  unreachable host call for different things from the reader. */}
              {profile?.analysis_error || t("unreadable")}
            </p>
          ) : null}

          {/* Stated before it is spent, every time. */}
          <p className="text-xs text-fg-subtle">{t("credits")}</p>
        </CardContent>
      </Card>

      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => analyze.mutate(undefined)} loading={isAnalyzing}>
          <Sparkles aria-hidden className="size-4" />
          {failed ? t("retry") : t("read")}
        </Button>
        <Button variant="ghost" onClick={onSkip}>
          {t("skip")}
        </Button>
      </div>
    </StepShell>
  );
}

/* ---------------------------------------------------------------- confirm */

/** The five things section 25 step 3 asks a customer to confirm. `id` is the message key. */
const CONFIRM_FIELDS: {
  key: keyof CompanyProfile;
  id: "product" | "industry" | "target" | "pricing" | "model";
  list?: boolean;
}[] = [
  { key: "products", id: "product", list: true },
  { key: "industry", id: "industry" },
  { key: "target_customers", id: "target", list: true },
  { key: "pricing_summary", id: "pricing" },
  { key: "business_model", id: "model" },
];

export function ConfirmStep({ onSkip }: { onSkip: () => void }) {
  const t = useTranslations("onboarding.confirm");
  const { profile, save, confirm } = useCompanyProfile();
  const [draft, setDraft] = React.useState<Record<string, string>>({});

  if (!profile) return null;

  const valueOf = (key: keyof CompanyProfile, list?: boolean): string => {
    if (draft[key] !== undefined) return draft[key];
    const value = profile[key];
    return list && Array.isArray(value) ? value.join(", ") : String(value ?? "");
  };

  const edited = Object.keys(draft).length > 0;

  async function saveAndConfirm() {
    if (edited) {
      const changes: Record<string, unknown> = {};
      for (const field of CONFIRM_FIELDS) {
        const value = draft[field.key];
        if (value === undefined) continue;
        changes[field.key] = field.list
          ? value
              .split(",")
              .map((part) => part.trim())
              .filter(Boolean)
          : value;
      }
      await save.mutateAsync(changes);
    }
    await confirm.mutateAsync();
  }

  return (
    <StepShell title={t("title")} description={t("description")}>
      <Card>
        <CardContent className="space-y-4 p-5">
          {CONFIRM_FIELDS.map((field) => (
            <div key={field.key}>
              <Input
                label={t(field.id)}
                value={valueOf(field.key, field.list)}
                onChange={(event) =>
                  setDraft((current) => ({ ...current, [field.key]: event.target.value }))
                }
                placeholder={t(`${field.id}Hint`)}
              />
              {/* An empty field is a finding, not a gap to fill in. The site
                  publishing no pricing is worth knowing. */}
              {!valueOf(field.key, field.list) ? (
                <p className="mt-1 text-xs text-fg-subtle">{t("didNotSay")}</p>
              ) : null}
            </div>
          ))}
        </CardContent>
      </Card>

      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={saveAndConfirm} loading={save.isPending || confirm.isPending}>
          <Check aria-hidden className="size-4" />
          {edited ? t("saveConfirm") : t("right")}
        </Button>
        <Button variant="ghost" onClick={onSkip}>
          {t("skip")}
        </Button>
      </div>
    </StepShell>
  );
}

/* -------------------------------------------------------------------- icp */

function IcpSummary({ icp }: { icp: ICP }) {
  const t = useTranslations("onboarding.icp");
  const rows: [string, string][] = [
    [t("industries"), icp.industries.join(", ")],
    [t("countries"), icp.countries.join(", ")],
    [t("size"), icp.employee_range || icp.business_size],
    [t("buyer"), icp.job_titles.join(", ")],
  ];

  return (
    <Card>
      <CardContent className="space-y-3 p-5">
        <p className="text-sm font-medium text-fg">{icp.name}</p>
        <dl className="grid gap-2 sm:grid-cols-2">
          {rows
            .filter(([, value]) => value)
            .map(([label, value]) => (
              <div key={label}>
                <dt className="text-xs uppercase tracking-wide text-fg-subtle">
                  {label}
                </dt>
                <dd className="text-sm text-fg-muted">{value}</dd>
              </div>
            ))}
        </dl>
        {icp.pain_signals.length ? (
          <div>
            <p className="text-xs uppercase tracking-wide text-fg-subtle">
              {t("watches")}
            </p>
            <div className="mt-1 flex flex-wrap gap-1.5">
              {/* The closed vocabulary is the point: each of these is
                  something the signal engine actually detects. */}
              {icp.pain_signals.map((signal, index) => (
                <Badge key={index} tone="accent">
                  {signal.type.replace(/_/g, " ")}
                </Badge>
              ))}
            </div>
          </div>
        ) : null}
        {icp.rationale ? <p className="text-sm text-fg-muted">{icp.rationale}</p> : null}
      </CardContent>
    </Card>
  );
}

export function IcpStep({ onSkip }: { onSkip: () => void }) {
  const t = useTranslations("onboarding.icp");
  const { icps, active, generate, activate } = useICPs();
  const draft = active ?? icps[0] ?? null;

  return (
    <StepShell title={t("title")} description={t("description")}>
      {draft ? <IcpSummary icp={draft} /> : null}

      <div className="flex flex-wrap items-center gap-3">
        {draft && !draft.is_active ? (
          <Button onClick={() => activate.mutate(draft.id)} loading={activate.isPending}>
            <Check aria-hidden className="size-4" />
            {t("use")}
          </Button>
        ) : (
          <Button onClick={() => generate.mutate()} loading={generate.isPending}>
            <Sparkles aria-hidden className="size-4" />
            {draft ? t("another") : t("draft")}
          </Button>
        )}
        <Button variant="ghost" onClick={onSkip}>
          {t("skip")}
        </Button>
      </div>
      {!draft ? <p className="text-xs text-fg-subtle">{t("credits")}</p> : null}
    </StepShell>
  );
}

/* ---------------------------------------------------------------- markets */

function MarketRow({
  market,
  selected,
  onToggle,
}: {
  market: MarketRecommendation;
  selected: boolean;
  onToggle: () => void;
}) {
  const tx = useTranslations();
  const locale = useLocale();
  return (
    <li>
      <button
        type="button"
        onClick={onToggle}
        aria-pressed={selected}
        className={cn(
          "w-full rounded-[var(--radius-card)] border p-3 text-left transition-colors",
          selected
            ? "border-accent bg-accent-subtle"
            : "border-border hover:border-border-strong",
        )}
      >
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium text-fg">
            {countryName(market.country.code, locale, market.country.name)}
          </span>
          <Badge
            tone={market.fit === "high" ? "hot" : market.fit === "low" ? "cold" : "warm"}
          >
            {tx.has(`fit.${market.fit}`)
              ? tx(`fit.${market.fit}`)
              : market.fit.replace("_", " ")}
          </Badge>
          <span className="tabular ml-auto text-xs text-fg-subtle">{market.score}</span>
        </div>
        {/* The reasoning, never just the number: section 28 requires each
            recommendation to explain itself, and a score nobody can argue
            with is a score nobody can check. */}
        <p className="mt-1 line-clamp-2 text-xs text-fg-muted">{market.reasoning}</p>
      </button>
    </li>
  );
}

export function MarketsStep({ onFinish }: { onFinish: () => void }) {
  const t = useTranslations("onboarding.markets");
  const { markets, selected, recommend, select } = useMarkets();
  const [chosen, setChosen] = React.useState<string[] | null>(null);
  const codes = chosen ?? selected.map((market) => market.country.code);

  const toggle = (code: string) =>
    setChosen(
      codes.includes(code) ? codes.filter((item) => item !== code) : [...codes, code],
    );

  return (
    <StepShell title={t("title")} description={t("description")}>
      {markets.length ? (
        <ul className="grid gap-2 sm:grid-cols-2">
          {markets.slice(0, 8).map((market) => (
            <MarketRow
              key={market.id}
              market={market}
              selected={codes.includes(market.country.code)}
              onToggle={() => toggle(market.country.code)}
            />
          ))}
        </ul>
      ) : (
        <Card>
          <CardContent className="space-y-2 p-5">
            <p className="text-sm text-fg-muted">{t("rankHint")}</p>
          </CardContent>
        </Card>
      )}

      <div className="flex flex-wrap items-center gap-3">
        {markets.length ? (
          <Button
            onClick={async () => {
              if (codes.length) await select.mutateAsync(codes);
              onFinish();
            }}
            loading={select.isPending}
            disabled={!codes.length}
          >
            <Check aria-hidden className="size-4" />
            {t("use", { count: codes.length })}
          </Button>
        ) : (
          <Button onClick={() => recommend.mutate(false)} loading={recommend.isPending}>
            <Sparkles aria-hidden className="size-4" />
            {t("rank")}
          </Button>
        )}
        <Button variant="ghost" onClick={onFinish}>
          {markets.length ? t("finishWithout") : t("skip")}
          <ArrowRight aria-hidden className="size-4" />
        </Button>
      </div>
    </StepShell>
  );
}
