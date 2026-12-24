"use client";

import {
  BarChart3,
  Bot,
  Building2,
  CalendarCheck,
  CreditCard,
  FileText,
  Globe2,
  Inbox,
  LayoutDashboard,
  Plug,
  Radar,
  Search,
  Settings,
  Sparkles,
  Target,
  Trophy,
  Users,
  Wallet,
} from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";

import { WordmarkLink } from "@/components/brand";
import { usePathname } from "next/navigation";
import * as React from "react";

import { useQuery } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type { CompanyProfile } from "@/lib/api/types";
import { COMPANY_PROFILE_QUERY_KEY } from "@/lib/hooks/use-company-profile";
import { useSession } from "@/lib/hooks/use-session";
import { cn } from "@/lib/utils";

/**
 * Sidebar structure is PRD section 115, verbatim in grouping and order.
 *
 * `capability` hides an item the current role cannot use. That is presentation
 * only -- the server authorises every request independently, so a hidden link
 * is a tidier UI, never a security boundary.
 */
interface NavItem {
  href: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  capability?: string;
  /** Shown only to a workspace whose active website is sold as a freelancer. */
  freelancerOnly?: boolean;
}

interface NavGroup {
  heading: string | null;
  items: NavItem[];
}

const NAV: NavGroup[] = [
  {
    heading: null,
    items: [{ href: "/dashboard", label: "overview", icon: LayoutDashboard }],
  },
  {
    heading: "findCustomers",
    items: [
      {
        href: "/company-profile",
        label: "yourCompany",
        icon: Building2,
        capability: "company_profile.view",
      },
      {
        href: "/prospects",
        label: "prospects",
        icon: Target,
        capability: "prospect.view",
      },
      { href: "/signals", label: "signals", icon: Radar, capability: "prospect.view" },
      { href: "/icp", label: "icp", icon: Sparkles, capability: "prospect.view" },
      { href: "/markets", label: "markets", icon: Globe2, capability: "prospect.view" },
      { href: "/demand", label: "demand", icon: Search, capability: "prospect.view" },
    ],
  },
  {
    heading: "engage",
    items: [
      {
        href: "/campaigns",
        label: "campaigns",
        icon: Sparkles,
        capability: "campaign.view",
      },
      { href: "/inbox", label: "inbox", icon: Inbox, capability: "conversation.view" },
      {
        href: "/agent",
        label: "agent",
        icon: Bot,
        capability: "conversation.view",
      },
      {
        href: "/pitch",
        label: "pitch",
        icon: FileText,
        capability: "campaign.manage",
        freelancerOnly: true,
      },
    ],
  },
  {
    heading: "sell",
    items: [
      {
        href: "/pipeline",
        label: "pipeline",
        icon: BarChart3,
        capability: "pipeline.view",
      },
      {
        href: "/meetings",
        label: "meetings",
        icon: CalendarCheck,
        capability: "pipeline.view",
      },
      {
        href: "/opportunities",
        label: "opportunities",
        icon: Trophy,
        capability: "pipeline.view",
      },
      {
        href: "/customers",
        label: "customers",
        icon: Users,
        capability: "pipeline.view",
      },
    ],
  },
  {
    heading: "analyze",
    items: [
      { href: "/revenue", label: "revenue", icon: Wallet, capability: "analytics.view" },
      { href: "/advisor", label: "advisor", icon: Bot, capability: "analytics.view" },
    ],
  },
  {
    heading: null,
    items: [
      {
        href: "/integrations",
        label: "integrations",
        icon: Plug,
        capability: "integration.manage",
      },
      {
        href: "/billing",
        label: "billing",
        icon: CreditCard,
        capability: "billing.view",
      },
      { href: "/settings", label: "settings", icon: Settings },
    ],
  },
];

export function AppSidebar() {
  const t = useTranslations("nav");
  const pathname = usePathname();
  const { can, isLoading } = useSession();
  // Read, not the hook with its onboarding side effects: this runs on every page.
  const { data: profile } = useQuery({
    queryKey: COMPANY_PROFILE_QUERY_KEY,
    queryFn: () => apiFetch<CompanyProfile>("/api/v1/intelligence/company-profile"),
    staleTime: 60_000,
  });
  const freelancer = profile?.seller_kind === "freelancer";

  return (
    <nav
      aria-label={t("main")}
      className="flex h-full w-60 shrink-0 flex-col gap-5 overflow-y-auto border-r border-border bg-bg-subtle px-3 py-4"
    >
      <WordmarkLink href="/dashboard" height={26} className="px-2" />

      {NAV.map((group, groupIndex) => {
        // While the session loads, show everything rather than flashing a
        // collapsed menu that then expands.
        // The one exception is an item only freelancers have: showing it to
        // everybody for a moment would be showing it to people it is not for.
        const items = isLoading
          ? group.items.filter((item) => !item.freelancerOnly || freelancer)
          : group.items.filter(
              (item) =>
                (!item.capability || can(item.capability)) &&
                (!item.freelancerOnly || freelancer),
            );
        if (items.length === 0) return null;

        return (
          <div
            key={group.heading ?? `group-${groupIndex}`}
            className="flex flex-col gap-1"
          >
            {group.heading ? (
              <h2 className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wider text-fg-subtle">
                {t(group.heading)}
              </h2>
            ) : null}

            {items.map((item) => {
              const active =
                pathname === item.href || pathname.startsWith(`${item.href}/`);
              const Icon = item.icon;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "flex items-center gap-2.5 rounded-[var(--radius-control)] px-2 py-2 text-sm transition-colors",
                    active
                      ? "bg-accent-subtle font-medium text-accent"
                      : "text-fg-muted hover:bg-surface hover:text-fg",
                  )}
                >
                  <Icon className="size-4 shrink-0" />
                  {t(item.label)}
                </Link>
              );
            })}
          </div>
        );
      })}
    </nav>
  );
}
