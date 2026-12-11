import type { MetadataRoute } from "next";

import { AI_CRAWLERS, PRIVATE_PATHS, SITE_URL } from "@/lib/site";

/**
 * Everyone may read the public pages; nobody needs the signed-in ones.
 *
 * The AI crawlers get their own group because a crawler that finds a group
 * naming it ignores the `*` group entirely -- so each repeats the same
 * disallow list rather than quietly being let into the product.
 */
export default function robots(): MetadataRoute.Robots {
  const disallow = [...PRIVATE_PATHS];
  return {
    rules: [
      { userAgent: "*", allow: "/", disallow },
      { userAgent: [...AI_CRAWLERS], allow: "/", disallow },
    ],
    sitemap: `${SITE_URL}/sitemap.xml`,
    host: SITE_URL,
  };
}
