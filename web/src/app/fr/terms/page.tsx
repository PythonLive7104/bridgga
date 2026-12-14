import { setRequestLocale } from "next-intl/server";

import { TermsPage, termsMetadata } from "@/components/marketing/pages/terms";

export function generateMetadata() {
  return termsMetadata("fr");
}

export default function Page() {
  setRequestLocale("fr");
  return <TermsPage locale="fr" />;
}
