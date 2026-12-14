import { setRequestLocale } from "next-intl/server";

import { WebsiteAuditPage, websiteAuditMetadata } from "@/components/marketing/pages/website-audit";

export function generateMetadata() {
  return websiteAuditMetadata("fr");
}

export default function Page() {
  setRequestLocale("fr");
  return <WebsiteAuditPage locale="fr" />;
}
