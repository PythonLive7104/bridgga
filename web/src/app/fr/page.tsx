import { setRequestLocale } from "next-intl/server";

import { HomePage, homeMetadata } from "@/components/marketing/pages/home";

export function generateMetadata() {
  return homeMetadata("fr");
}

export default function Page() {
  setRequestLocale("fr");
  return <HomePage locale="fr" />;
}
