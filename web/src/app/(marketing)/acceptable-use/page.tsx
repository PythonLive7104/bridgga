import { setRequestLocale } from "next-intl/server";

import {
  AcceptableUsePage,
  acceptableUseMetadata,
} from "@/components/marketing/pages/acceptable-use";

export function generateMetadata() {
  return acceptableUseMetadata("en");
}

export default function Page() {
  setRequestLocale("en");
  return <AcceptableUsePage />;
}
