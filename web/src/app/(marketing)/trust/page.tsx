import { withSocial } from "@/lib/seo";
import type { Metadata } from "next";

import { Clause, LegalPage } from "@/components/marketing/legal-page";
import { HOSTING_PROVIDER } from "@/lib/site";

export const metadata: Metadata = withSocial({
  title: "Trust centre",
  description:
    "How Bridgga protects your data: security controls, data handling, compliance features, subprocessors and incident response. Including what we do not have.",
  alternates: { canonical: "/trust" },
});

const SUBPROCESSORS: { name: string; purpose: string; when: string }[] = [
  {
    name: "Resend",
    purpose: "Sending account emails (verification, password reset, notices).",
    when: "Always, for account email.",
  },
  {
    name: "OpenAI or Anthropic",
    purpose: "AI research, scoring explanations and message drafts.",
    when: "When AI features are used. The provider is chosen by configuration.",
  },
  {
    name: "Bachs",
    purpose: "Taking card payments for subscriptions.",
    when: "When you buy a paid plan.",
  },
  {
    name: "Sentry",
    purpose: "Error reports so we can fix faults.",
    when: "If error tracking is enabled on the deployment.",
  },
  {
    name: "Google and Microsoft",
    purpose:
      "Sending and reading mail, and reading busy times, for accounts you connect.",
    when: "Only if you connect a Gmail, Microsoft 365 or calendar account.",
  },
];

export default function TrustPage() {
  return (
    <LegalPage
      title="Trust centre"
      updated="2026-12-06"
      intro="What we do to protect your data, stated plainly, including what we do not yet have. If a claim is not on this page, do not assume it is true."
    >
      <Clause title="Security">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            Every workspace is isolated: queries are scoped to your organisation by the
            application layer, and an automated test suite checks that one organisation
            cannot read another’s data.
          </li>
          <li>
            Mailbox, calendar and webhook credentials are encrypted at rest and never
            returned by the API. Passwords are stored as hashes.
          </li>
          <li>
            Traffic is encrypted in transit (TLS). Session cookies are HttpOnly and
            SameSite.
          </li>
          <li>
            Roles limit what each person in a workspace can see and change, and sensitive
            actions are written to an audit log.
          </li>
          <li>
            Pages fetched on your behalf (for example a prospect’s website) go through a
            hardened fetcher that blocks internal and private network addresses.
          </li>
          <li>
            Rate limits and an AI spending cap limit the damage a leaked key or a runaway
            script can do.
          </li>
        </ul>
      </Clause>

      <Clause title="Certifications">
        <p>
          We do not hold SOC 2 or ISO 27001 certification. We have not had an independent
          penetration test. If your procurement needs either, tell us, and treat this
          product accordingly until we do.
        </p>
      </Clause>

      <Clause title="Privacy and data handling">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            You can export your workspace data and delete your workspace or your own login
            from Settings. Deletion has a 14-day grace period you can cancel, then is
            permanent.
          </li>
          <li>
            Each prospect record keeps its source. A data provider is used only after its
            licence has been reviewed.
          </li>
          <li>
            Details:{" "}
            <a className="text-accent hover:underline" href="/privacy">
              privacy policy
            </a>
            .
          </li>
        </ul>
      </Clause>

      <Clause title="Compliance features">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            One-click unsubscribe on every message, and a suppression list that blocks any
            later send to that address.
          </li>
          <li>
            A pre-launch check that blocks campaigns missing a postal address, aimed at
            suppressed recipients, or breaking regional rules.
          </li>
          <li>
            These features help you comply. They do not make a campaign lawful on their
            own: you remain responsible for who you contact and why.
          </li>
        </ul>
      </Clause>

      <section id="subprocessors" className="scroll-mt-24">
        <h2 className="mb-3 text-lg font-semibold text-fg">Subprocessors</h2>
        <div className="overflow-x-auto rounded-[var(--radius-card)] border border-border">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">
              Companies that process data on our behalf
            </caption>
            <thead className="bg-bg-subtle text-fg-subtle">
              <tr>
                <th scope="col" className="px-4 py-2 font-medium">
                  Provider
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  Purpose
                </th>
                <th scope="col" className="px-4 py-2 font-medium">
                  When
                </th>
              </tr>
            </thead>
            <tbody>
              {SUBPROCESSORS.map((row) => (
                <tr key={row.name} className="border-t border-border align-top">
                  <th scope="row" className="px-4 py-3 font-medium text-fg">
                    {row.name}
                  </th>
                  <td className="px-4 py-3">{row.purpose}</td>
                  <td className="px-4 py-3">{row.when}</td>
                </tr>
              ))}
              {HOSTING_PROVIDER ? (
                <tr className="border-t border-border align-top">
                  <th scope="row" className="px-4 py-3 font-medium text-fg">
                    {HOSTING_PROVIDER}
                  </th>
                  <td className="px-4 py-3">Hosting and storage.</td>
                  <td className="px-4 py-3">Always.</td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </section>

      <Clause title="Availability and backups">
        <p>
          The database is backed up nightly and backups are kept for 14 days. We do not
          yet publish a status page or an uptime commitment. We will add both before we
          offer any service-level agreement.
        </p>
      </Clause>

      <Clause title="Incident response">
        <p>
          If we find that your data has been exposed, we will tell the affected account
          holders without undue delay, say what happened and what was affected, and tell
          you what to do. We will tell regulators where the law requires it.
        </p>
      </Clause>

      <Clause title="Reporting a security issue">
        <p>
          Please write to the contact address below with the details, and give us a
          reasonable time to fix the problem before you share it. We will not take action
          against good-faith research.
        </p>
      </Clause>
    </LegalPage>
  );
}
