import { setRequestLocale } from "next-intl/server";

import { FreelancersPage, freelancersMetadata } from "@/components/marketing/pages/freelancers";

export function generateMetadata() {
  return freelancersMetadata("en");
}

export default function Page() {
  setRequestLocale("en");
  return <FreelancersPage locale="en" />;
}
