"use client";

import { ArrowRight, FileText, Quote, Radar } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { usePathname } from "next/navigation";

import { countryName } from "@/lib/country";

/**
 * The panel beside the auth forms.
 *
 * Sign-up and sign-in get different artwork and different copy, because the
 * two readers are not the same person. Someone signing up may never have seen
 * the product and needs to know what it does; someone signing in already
 * knows, so that side carries what the product is *for* rather than a pitch.
 *
 * The artwork is drawn here rather than photographed. Stock photography of
 * "African business" is both a licensing liability and a cliché, and a
 * generic boardroom says nothing about what this software does. These say
 * something: one is the ten launch markets, the other is the evidence trail
 * that is the actual product claim. Both are a few KB, both follow the theme,
 * and neither goes blurry on a high-density screen.
 */

/** The ten launch markets (PRD section 30), by country code. */
const MARKETS = [
  ["NG", "Nigeria"],
  ["KE", "Kenya"],
  ["GH", "Ghana"],
  ["ZA", "South Africa"],
  ["EG", "Egypt"],
  ["RW", "Rwanda"],
  ["UG", "Uganda"],
  ["TZ", "Tanzania"],
  ["SN", "Senegal"],
  ["CI", "Côte d'Ivoire"],
] as const;

/**
 * A deliberately coarse, dot-matrix Africa.
 *
 * Stylised rather than cartographic on purpose: a low-fidelity map that is
 * obviously a graphic reads as a decision, where a half-accurate outline just
 * reads as a bad map. `#` is land, `o` is a highlighted launch market, and the
 * lone column on the right is Madagascar.
 */
const AFRICA = [
  "..######.......",
  ".#########.....",
  ".##########....",
  "..##########...",
  ".###########...",
  "####o#######...",
  "###########o...",
  ".####o######...",
  "..####o#####o..",
  "..##########o..",
  "...####o#####..",
  "....####o####..",
  "....#########..",
  "....########...",
  "....#######..#.",
  ".....######..#.",
  ".....#####...#.",
  "......####...#.",
  "......o###.....",
  ".......###.....",
  ".......##......",
  "........#......",
];

const CELL = 9;
const DOT = 2.6;

function AfricaMap() {
  const t = useTranslations("authShowcase");
  // Widest row rather than the first: the rows are hand-drawn, and reading
  // one of them would clip the map if that row were ever the short one.
  const columns = AFRICA.reduce((widest, row) => Math.max(widest, row.length), 0);
  const width = columns * CELL;
  const height = AFRICA.length * CELL;

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      className="h-auto w-full max-w-[22rem]"
      role="img"
      aria-label={t("mapAria")}
    >
      {AFRICA.flatMap((row, y) =>
        [...row].map((cell, x) => {
          if (cell === ".") return null;
          const highlighted = cell === "o";
          return (
            <circle
              key={`${x}-${y}`}
              cx={x * CELL + CELL / 2}
              cy={y * CELL + CELL / 2}
              r={highlighted ? DOT * 1.5 : DOT}
              className={highlighted ? "fill-accent" : "fill-fg"}
              opacity={highlighted ? 1 : 0.22}
            />
          );
        }),
      )}
    </svg>
  );
}

/**
 * The evidence trail, drawn as the product actually renders it: a claim, the
 * line it was read from, and where. PRD section 58 is the reason this exists
 * at all, so it is the right thing to show someone returning to the product.
 */
function EvidenceTrail() {
  const t = useTranslations("authShowcase");
  return (
    <div className="w-full max-w-sm space-y-3" aria-hidden>
      <div className="rounded-[var(--radius-card)] border border-border bg-surface/70 p-4 shadow-[var(--shadow-card)] backdrop-blur">
        <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-accent">
          <Radar className="size-3.5" />
          {t("hiring")}
        </div>
        <p className="mt-2 text-sm text-fg">{t("hiringClaim")}</p>
        <div className="mt-3 flex items-center gap-2 border-t border-border/70 pt-2 text-xs text-fg-subtle">
          <Quote className="size-3" />
          <span className="truncate">{t("hiringSource")}</span>
        </div>
      </div>

      <div className="flex items-center gap-2 pl-4 text-xs text-fg-subtle">
        <span className="h-6 w-px bg-border" />
        <ArrowRight className="size-3.5" />
        {t("becomes")}
      </div>

      <div className="rounded-[var(--radius-card)] border border-border bg-surface/70 p-4 shadow-[var(--shadow-card)] backdrop-blur">
        <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-fg-muted">
          <FileText className="size-3.5" />
          {t("whyContact")}
        </div>
        <p className="mt-2 text-sm text-fg">{t("whyBody")}</p>
      </div>
    </div>
  );
}

export function AuthShowcase({ variant }: { variant: "signup" | "signin" }) {
  const t = useTranslations("authShowcase");
  const locale = useLocale();
  const eyebrow = t(`${variant}.eyebrow`);
  const headline = t(`${variant}.headline`);
  const body = [t(`${variant}.body1`), t(`${variant}.body2`)];
  const art = variant === "signup" ? <AfricaMap /> : <EvidenceTrail />;
  const footer =
    variant === "signup" ? (
      <ul className="flex flex-wrap gap-x-3 gap-y-1.5 text-xs text-fg-subtle">
        {MARKETS.map(([code, name]) => (
          <li key={code}>{countryName(code, locale, name)}</li>
        ))}
      </ul>
    ) : (
      <p className="text-xs text-fg-subtle">{t("signin.footer")}</p>
    );

  return (
    <div className="relative flex h-full flex-col">
      {/* Grid wash. Texture only, so it is hidden from assistive technology
          and can never intercept a click meant for the content. */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 -z-10 opacity-40"
        style={{
          backgroundImage:
            "linear-gradient(to right, var(--border) 1px, transparent 1px), linear-gradient(to bottom, var(--border) 1px, transparent 1px)",
          backgroundSize: "56px 56px",
          maskImage: "radial-gradient(ellipse 80% 60% at 30% 40%, black, transparent)",
          WebkitMaskImage:
            "radial-gradient(ellipse 80% 60% at 30% 40%, black, transparent)",
        }}
      />
      <div
        aria-hidden
        className="pointer-events-none absolute -left-32 top-1/4 -z-10 size-[32rem] rounded-full bg-accent/10 blur-3xl"
      />

      <div className="my-auto max-w-xl py-10">
        <p className="text-xs font-medium uppercase tracking-[0.12em] text-accent">
          {eyebrow}
        </p>
        <h2 className="mt-3 text-balance text-4xl font-semibold leading-tight tracking-tight text-fg">
          {headline}
        </h2>
        {body.map((paragraph) => (
          <p
            key={paragraph}
            className="mt-4 text-pretty text-[0.9375rem] leading-relaxed text-fg-muted"
          >
            {paragraph}
          </p>
        ))}

        <div className="mt-10 flex justify-start">{art}</div>

        <div className="mt-8">{footer}</div>
      </div>
    </div>
  );
}

/**
 * Picks the panel from the route, so the layout can stay a server component
 * and neither page has to remember to pass its own variant.
 */
export function AuthPanel() {
  const pathname = usePathname();
  return <AuthShowcase variant={pathname?.includes("/signup") ? "signup" : "signin"} />;
}
