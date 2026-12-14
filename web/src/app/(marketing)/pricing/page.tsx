import { setRequestLocale } from "next-intl/server";

import { PricingPage, pricingMetadata } from "@/components/marketing/pages/pricing";

/** Fetched at most every five minutes, so a price change shows without a deploy. */
export const revalidate = 300;

export function generateMetadata() {
  return pricingMetadata("en");
}

export default function Page() {
  setRequestLocale("en");
  return <PricingPage locale="en" />;
}
