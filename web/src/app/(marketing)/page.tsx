import { setRequestLocale } from "next-intl/server";

import { HomePage, homeMetadata } from "@/components/marketing/pages/home";

export function generateMetadata() {
  return homeMetadata("en");
}

export default function Page() {
  setRequestLocale("en");
  return <HomePage locale="en" />;
}
