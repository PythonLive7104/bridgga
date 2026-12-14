import { setRequestLocale } from "next-intl/server";

import { TrustPage, trustMetadata } from "@/components/marketing/pages/trust";

export function generateMetadata() {
  return trustMetadata("fr");
}

export default function Page() {
  setRequestLocale("fr");
  return <TrustPage locale="fr" />;
}
