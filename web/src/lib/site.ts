/**
 * Facts about the business that appear on public pages.
 *
 * Read from the environment, never invented here. A legal page that names a
 * company, an address or a contact address must name the real ones, so each
 * value is blank until the operator sets it and the pages leave out any line
 * whose value is blank rather than printing a placeholder.
 */
export const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000";
export const SITE_NAME = "Bridgga";
/** The registered company that operates the product. */
export const LEGAL_ENTITY = process.env.NEXT_PUBLIC_LEGAL_ENTITY ?? "";
/** Where the company is registered and its postal address. */
export const LEGAL_ADDRESS = process.env.NEXT_PUBLIC_LEGAL_ADDRESS ?? "";
export const CONTACT_EMAIL = process.env.NEXT_PUBLIC_CONTACT_EMAIL ?? "";
/** The infrastructure provider, once production is hosted. */
export const HOSTING_PROVIDER = process.env.NEXT_PUBLIC_HOSTING_PROVIDER ?? "";

/** The public pages that exist. The sitemap and the footer both read this. */
export const PUBLIC_PAGES = [
  { path: "/", label: "Home", priority: 1 },
  { path: "/pricing", label: "Pricing", priority: 0.9 },
  { path: "/freelancers", label: "For freelancers", priority: 0.8 },
  { path: "/tools/website-audit", label: "Website sales audit", priority: 0.8 },
  { path: "/trust", label: "Trust centre", priority: 0.6 },
  { path: "/privacy", label: "Privacy policy", priority: 0.4 },
  { path: "/terms", label: "Terms of service", priority: 0.4 },
  { path: "/acceptable-use", label: "Acceptable use policy", priority: 0.4 },
] as const;

/** Pages of the signed-in product and one-off links, never to be indexed. */
export const PRIVATE_PATHS = [
  "/advisor",
  "/agent",
  "/pitch",
  "/billing",
  "/campaigns",
  "/company-profile",
  "/customers",
  "/dashboard",
  "/demand",
  "/icp",
  "/inbox",
  "/integrations",
  "/markets",
  "/meetings",
  "/onboarding",
  "/opportunities",
  "/pipeline",
  "/prospects",
  "/revenue",
  "/settings",
  "/signals",
  "/auth/",
  "/api/",
  "/book/",
  "/unsubscribe/",
] as const;

/** What the product is, in one sentence an answer engine can quote. */
export const SITE_DESCRIPTION =
  "Bridgga is an AI customer-acquisition tool: give it your website and it drafts who you " +
  "should sell to and where, scores prospects with the evidence behind each score, drafts " +
  "outreach for you to approve, and tracks replies through to revenue.";

/**
 * Crawlers that fetch pages for search and AI answers. Named so they are
 * allowed on purpose: a site that wants to be quoted should say so, and one
 * that does not can delete a line here.
 */
export const AI_CRAWLERS = [
  "GPTBot",
  "OAI-SearchBot",
  "ChatGPT-User",
  "ClaudeBot",
  "Claude-SearchBot",
  "Claude-User",
  "PerplexityBot",
  "Perplexity-User",
  "Google-Extended",
  "Applebot-Extended",
] as const;
