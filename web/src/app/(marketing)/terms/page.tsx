import { setRequestLocale } from "next-intl/server";

import { TermsPage, termsMetadata } from "@/components/marketing/pages/terms";

export function generateMetadata() {
  return termsMetadata("en");
}

export default function Page() {
  setRequestLocale("en");
  return <TermsPage locale="en" />;
}
