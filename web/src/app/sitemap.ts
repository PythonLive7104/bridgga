import type { MetadataRoute } from "next";

import { localePath } from "@/i18n/marketing";
import { PUBLIC_PAGES, SITE_URL } from "@/lib/site";

/**
 * Lists only pages that exist, in both languages, each pointing at its
 * translation so search engines show the right one to the right reader. A
 * sitemap naming 404s teaches crawlers to distrust the rest.
 */
export default function sitemap(): MetadataRoute.Sitemap {
  const address = (locale: "en" | "fr", path: string) => {
    const full = localePath(locale, path);
    return `${SITE_URL}${full === "/" ? "" : full}`;
  };

  return PUBLIC_PAGES.flatMap((page) =>
    (["en", "fr"] as const).map((locale) => ({
      url: address(locale, page.path),
      changeFrequency: page.path === "/" ? ("weekly" as const) : ("monthly" as const),
      priority: page.priority,
      alternates: {
        languages: { en: address("en", page.path), fr: address("fr", page.path) },
      },
    })),
  );
}
