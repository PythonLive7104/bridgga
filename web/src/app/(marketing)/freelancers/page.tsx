import { withSocial } from "@/lib/seo";
import type { Metadata } from "next";
import Link from "next/link";

import { JsonLd, breadcrumbSchema, faqSchema } from "@/components/marketing/json-ld";
import { Section, SectionHeading } from "@/components/marketing/section";
import { SITE_NAME, SITE_URL } from "@/lib/site";

const TITLE = "Cold email and job pitches for freelancers";
const DESCRIPTION =
  "Give Bridgga your portfolio site. It finds clients who hire people like you and drafts pitches from your own services and results. You send them.";

export const metadata: Metadata = withSocial({
  title: TITLE,
  description: DESCRIPTION,
  alternates: { canonical: "/freelancers" },
  openGraph: {
    title: `${TITLE} | ${SITE_NAME}`,
    description: DESCRIPTION,
    url: "/freelancers",
  },
});

const STEPS = [
  {
    title: "Say you are a freelancer",
    body: "One choice. From then on the product assumes you are one person selling your own time, not a company with a team.",
  },
  {
    title: "Write down what you offer",
    body: "Your services, your rates if you want to show them, when you are free, and past results you can point to, each with a link if you have one. You write these yourself.",
  },
  {
    title: "Let it read your portfolio",
    body: "It reads your site and drafts a profile of what you do and who it suits. You can edit every line.",
  },
  {
    title: "See which clients hire people like you",
    body: "It drafts a description of your best-fit client and ranks countries to look in, with the reasoning shown. These are suggestions you can change.",
  },
  {
    title: "Pitch a job you found",
    body: "Paste a job post or a request for help. You get a short reply in your own voice, a note on whether the job really fits, and what to ask before you send.",
  },
  {
    title: "Read it, change it, send it yourself",
    body: "Drafts are for you to approve. The product does not send a pitch for you.",
  },
];

const WONT = [
  "Invent a result. Only results you typed are ever mentioned, word for word.",
  "Claim years of experience, clients or projects you did not tell it about.",
  "Offer a price, a deadline, a guarantee or a meeting time on your behalf.",
  "Send anything on its own.",
  "Promise you clients. Results depend on your work, your market and your offer.",
];

const FAQ = [
  {
    question: "Can a freelancer use Bridgga?",
    answer:
      "Yes. Choose the freelancer option on your company page and add your services, rates and past results. The ideal-client suggestions and the pitch drafts are then written for one person selling their own work.",
  },
  {
    question: "Will it make up results or experience for me?",
    answer:
      "No. It may only mention past results you wrote yourself, copied exactly as written. A draft that cites anything else, or states a number or a number of years that you did not provide, is thrown away rather than shown. If you add no results, it claims none.",
  },
  {
    question: "Does it find job posts for me?",
    answer:
      "No. You paste a post you found, on a job board, a forum or in an email, and it drafts a reply. It does not search job boards.",
  },
  {
    question: "Does it find clients' email addresses?",
    answer:
      "Not yet. Today you bring your own list of prospects as a CSV file. Connecting a prospect-data provider is planned and is not live.",
  },
  {
    question: "Is cold email allowed?",
    answer:
      "Rules differ by country. Bridgga sends only from your own verified domain and honours unsubscribes immediately, but you remain responsible for following the law where you and your recipients are.",
  },
  {
    question: "What does it cost?",
    answer:
      "There is a free plan, and it covers more than one website, which suits a freelancer with separate services. Paid plans and prices are on the pricing page.",
  },
];

export default function FreelancersPage() {
  return (
    <>
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@graph": [
            breadcrumbSchema([
              { name: "Home", url: SITE_URL },
              { name: "For freelancers", url: `${SITE_URL}/freelancers` },
            ]),
            {
              "@type": "WebPage",
              name: TITLE,
              description: DESCRIPTION,
              url: `${SITE_URL}/freelancers`,
            },
            faqSchema(FAQ),
          ],
        }}
      />

      <Section>
        <SectionHeading level={1} eyebrow="For freelancers" title={TITLE} />
        <p className="mx-auto mt-6 max-w-2xl text-center text-lg text-fg-muted">
          Bridgga helps a freelancer find clients and write to them. It reads your
          portfolio site, works out which kinds of client hire people like you, and drafts
          pitches from the services and results you tell it about, and nothing else.
        </p>
        <div className="mt-8 flex flex-col items-center justify-center gap-3 sm:flex-row">
          <Link
            href="/auth/signup"
            className="inline-flex h-12 items-center justify-center rounded-[var(--radius-control)] bg-accent px-7 text-base font-medium text-accent-fg transition-colors hover:bg-accent-hover"
          >
            Start free
          </Link>
          <Link
            href="/pricing"
            className="inline-flex h-12 items-center justify-center rounded-[var(--radius-control)] border border-border bg-surface px-7 text-base font-medium text-fg transition-colors hover:border-border-strong"
          >
            See pricing
          </Link>
        </div>
      </Section>

      <Section tone="subtle" aria-labelledby="how-heading">
        <SectionHeading title="How it works for one person" />
        <ol
          id="how-heading"
          className="mx-auto mt-12 grid max-w-4xl gap-4 sm:grid-cols-2"
        >
          {STEPS.map((step, index) => (
            <li
              key={step.title}
              className="rounded-[var(--radius-card)] border border-border bg-surface p-6"
            >
              <p className="text-sm font-medium text-accent">Step {index + 1}</p>
              <h3 className="mt-1 text-lg font-semibold text-fg">{step.title}</h3>
              <p className="mt-2 text-sm text-fg-muted">{step.body}</p>
            </li>
          ))}
        </ol>
      </Section>

      <Section aria-labelledby="wont-heading">
        <SectionHeading title="What it will not do" />
        <ul id="wont-heading" className="mx-auto mt-10 max-w-2xl space-y-3">
          {WONT.map((line) => (
            <li
              key={line}
              className="rounded-[var(--radius-card)] border border-border bg-surface px-5 py-4 text-fg-muted"
            >
              {line}
            </li>
          ))}
        </ul>
      </Section>

      <Section tone="subtle" aria-labelledby="faq-heading">
        <SectionHeading title="Questions freelancers ask" />
        <dl id="faq-heading" className="mx-auto mt-10 max-w-2xl space-y-6">
          {FAQ.map((item) => (
            <div key={item.question}>
              <dt className="font-medium text-fg">{item.question}</dt>
              <dd className="mt-1 text-fg-muted">{item.answer}</dd>
            </div>
          ))}
        </dl>
      </Section>
    </>
  );
}
