import { setRequestLocale } from "next-intl/server";

import { PrivacyPage, privacyMetadata } from "@/components/marketing/pages/privacy";

export function generateMetadata() {
  return privacyMetadata("fr");
}

export default function Page() {
  setRequestLocale("fr");
  return <PrivacyPage locale="fr" />;
}
