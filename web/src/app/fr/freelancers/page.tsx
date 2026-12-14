import { setRequestLocale } from "next-intl/server";

import { FreelancersPage, freelancersMetadata } from "@/components/marketing/pages/freelancers";

export function generateMetadata() {
  return freelancersMetadata("fr");
}

export default function Page() {
  setRequestLocale("fr");
  return <FreelancersPage locale="fr" />;
}
