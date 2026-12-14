import { setRequestLocale } from "next-intl/server";

import { WebsiteAuditPage, websiteAuditMetadata } from "@/components/marketing/pages/website-audit";

export function generateMetadata() {
  return websiteAuditMetadata("en");
}

export default function Page() {
  setRequestLocale("en");
  return <WebsiteAuditPage locale="en" />;
}
