import { IntlShell } from "@/components/layout/intl-shell";

/**
 * The booking page is dynamic already (it takes a slug), so reading the
 * language cookie here costs nothing. The rest of the public site stays static.
 */
export default function BookingLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return <IntlShell>{children}</IntlShell>;
}
