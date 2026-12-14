import { setRequestLocale } from "next-intl/server";

import { PrivacyPage, privacyMetadata } from "@/components/marketing/pages/privacy";

export function generateMetadata() {
  return privacyMetadata("en");
}

export default function Page() {
  setRequestLocale("en");
  return <PrivacyPage locale="en" />;
}
