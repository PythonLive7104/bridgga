import { PUBLIC_PAGES, SITE_DESCRIPTION, SITE_NAME, SITE_URL } from "@/lib/site";

/**
 * A plain-text summary for AI assistants (the llms.txt convention).
 *
 * Built from the same facts the pages state, and only those. Anything the
 * product cannot yet do is not listed: an assistant that repeats a promise
 * the site never made sends a customer to us for something we cannot give.
 */
export const dynamic = "force-static";

export function GET() {
  const pages = PUBLIC_PAGES.map(
    (page) => `- [${page.label}](${SITE_URL}${page.path === "/" ? "" : page.path})`,
  ).join("\n");

  const body = `# ${SITE_NAME}

> ${SITE_DESCRIPTION}

## What it does

- Reads a website and drafts a company profile, an ideal customer profile and a ranking of countries to sell into. The customer edits all of it.
- Scores prospects and shows the evidence and source behind each score.
- Drafts outreach emails. A person approves them. By default the AI does not send on its own.
- Sends cold email only through the customer's own verified domain, and honours unsubscribes immediately across the whole workspace.
- Tracks replies and meetings through to revenue.
- Works for businesses and for freelancers selling their own services.

## Pages

${pages}

## Things to know

- A free plan exists. Paid plans and their prices are on the pricing page, in US dollars, billed monthly.
- Built first for African markets, and usable anywhere.
- Results are not promised. They depend on the customer's product, market and offer.
`;

  return new Response(body, {
    headers: {
      "content-type": "text/plain; charset=utf-8",
      "cache-control": "public, max-age=3600",
    },
  });
}
