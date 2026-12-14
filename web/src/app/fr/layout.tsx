import { MarketingShell } from "@/components/marketing/shell";

/** The French public site, under /fr. English stays at the root. */
export default function FrenchMarketingLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return <MarketingShell locale="fr">{children}</MarketingShell>;
}
