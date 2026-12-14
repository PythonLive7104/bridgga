import { setRequestLocale } from "next-intl/server";

import { TrustPage, trustMetadata } from "@/components/marketing/pages/trust";

export function generateMetadata() {
  return trustMetadata("en");
}

export default function Page() {
  setRequestLocale("en");
  return <TrustPage locale="en" />;
}
