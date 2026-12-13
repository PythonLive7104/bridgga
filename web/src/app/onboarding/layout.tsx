import type { Metadata } from "next";

import { IntlShell } from "@/components/layout/intl-shell";

export const metadata: Metadata = { robots: { index: false, follow: false } };

export default function OnboardingLayout({ children }: { children: React.ReactNode }) {
  return <IntlShell>{children}</IntlShell>;
}
