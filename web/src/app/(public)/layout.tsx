import { SiteFooter } from "@/components/marketing/site-footer";
import { SiteHeader } from "@/components/marketing/site-header";

/**
 * Pages reached from an email or a link: a booking page and the unsubscribe
 * page. They keep the site's header and footer in English and choose their own
 * language, so they are not part of the prerendered, per-language site.
 */
export default function PublicToolsLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <div className="flex min-h-dvh flex-col">
      <SiteHeader locale="en" />
      <main id="main" className="flex-1">
        {children}
      </main>
      <SiteFooter locale="en" />
    </div>
  );
}
