import { withSocial } from "@/lib/seo";
import type { Metadata } from "next";

import { Clause, LegalPage } from "@/components/marketing/legal-page";
import { CONTACT_EMAIL, LEGAL_ENTITY, SITE_NAME } from "@/lib/site";

export const metadata: Metadata = withSocial({
  title: "Privacy policy",
  description:
    "What personal data Bridgga holds, why, who sees it, how long it is kept, and how to export or delete it.",
  alternates: { canonical: "/privacy" },
});

export default function PrivacyPage() {
  const who = LEGAL_ENTITY || SITE_NAME;
  return (
    <LegalPage
      title="Privacy policy"
      updated="2026-12-06"
      intro={`This explains what ${who} (“we”) does with personal data when you use ${SITE_NAME}. It covers two groups of people: customers who use the product, and the business contacts our customers reach out to.`}
    >
      <Clause title="1. Two roles">
        <p>
          For your own account (your name, email, login and billing details) we decide why
          and how the data is used. We are the controller.
        </p>
        <p>
          For the prospects and contacts you upload, discover or message through the
          product, you decide why and how. We process that data on your behalf, as your
          processor, and only to provide the service. You are responsible for having a
          lawful basis to contact the people you target.
        </p>
      </Clause>

      <Clause title="2. What we hold">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            Account data: name, email address, password (stored as a hash), organisation
            and role.
          </li>
          <li>
            Billing data: plan, payment status and receipts. Card numbers are handled by
            our payment provider and never stored by us; we keep the card brand and last
            four digits for your receipts.
          </li>
          <li>
            Workspace data: the company profile and ideal customer profiles you create,
            and the prospects, companies, notes, campaigns, messages, replies, meetings
            and revenue records in your workspace.
          </li>
          <li>
            Connected accounts: if you connect a mailbox or calendar we store an encrypted
            credential. For calendars we read only the times you are busy, never titles,
            notes or guests.
          </li>
          <li>
            Logs: requests, errors and an audit trail of sensitive actions (who did what,
            and when).
          </li>
        </ul>
      </Clause>

      <Clause title="3. Where prospect data comes from">
        <p>
          Prospect data comes from lists you import, from public business information, and
          from any data provider we have connected and reviewed. Each record keeps its
          source, so you can see where it came from. We do not sell scraped personal data.
        </p>
      </Clause>

      <Clause title="4. How we use it">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            To run the product: sign you in, show your workspace, send the messages you
            choose to send, and record replies and outcomes.
          </li>
          <li>
            To generate research, scores and message drafts with AI. Relevant text from
            your workspace and public web pages is sent to our AI provider for that
            request.
          </li>
          <li>
            To protect the service: abuse prevention, rate limits and security monitoring.
          </li>
          <li>To bill you and to contact you about your account.</li>
        </ul>
        <p>
          We do not use your workspace data to train AI models, and we do not allow our AI
          providers to do so with data sent through our service where their terms let us
          opt out.
        </p>
      </Clause>

      <Clause title="5. Opt-outs and suppression">
        <p>
          Every outreach message carries an unsubscribe link. When someone opts out,
          replies asking to stop, or complains, their address is added to a suppression
          list and no further messages are sent to it from any campaign in your workspace.
        </p>
        <p>
          If you are a business contact and want us to stop processing your data, use the
          unsubscribe link in the message you received or write to us at the address
          below.
        </p>
      </Clause>

      <Clause title="6. Who else sees data">
        <p>
          We use service providers to run the product. They are listed on our{" "}
          <a className="text-accent hover:underline" href="/trust#subprocessors">
            trust centre
          </a>
          . We share data with them only as needed to provide the service. We disclose
          data to authorities only where the law requires it.
        </p>
      </Clause>

      <Clause title="7. Cookies and tracking">
        <p>
          We use a session cookie and a security (CSRF) cookie so you can sign in, and
          local storage to remember your light or dark theme. We do not use advertising
          cookies or third-party analytics trackers on this site.
        </p>
      </Clause>

      <Clause title="8. How long we keep it">
        <p>
          Workspace data is kept while your account is open. When you delete a workspace,
          it is held for a 14-day grace period in which you can cancel, and is then
          permanently deleted. Records we must keep by law (such as invoices) are kept for
          the legally required period. Backups expire on their normal schedule.
        </p>
      </Clause>

      <Clause title="9. Your rights">
        <p>
          You can export your workspace data and delete your workspace or your own login
          from Settings, without contacting us. Depending on where you live you may also
          have the right to access, correct, restrict or object to our use of your data,
          and to complain to your data protection authority (for example the Nigeria Data
          Protection Commission, or your national equivalent).
        </p>
      </Clause>

      <Clause title="10. International transfers">
        <p>
          Our providers may process data in other countries. Where the law requires a
          safeguard for such transfers, we rely on the mechanisms it recognises.
        </p>
      </Clause>

      <Clause title="11. Security">
        <p>
          Described in plain terms on our{" "}
          <a className="text-accent hover:underline" href="/trust">
            trust centre
          </a>
          . No system is perfectly secure, and we will tell affected customers promptly if
          a breach affects their data.
        </p>
      </Clause>

      <Clause title="12. Changes and contact">
        <p>
          If we change this policy in a way that matters, we will tell account holders by
          email and update the date above.
          {CONTACT_EMAIL
            ? " Questions: "
            : " Contact details are at the foot of this page."}
          {CONTACT_EMAIL ? (
            <a className="text-accent hover:underline" href={`mailto:${CONTACT_EMAIL}`}>
              {CONTACT_EMAIL}
            </a>
          ) : null}
        </p>
      </Clause>
    </LegalPage>
  );
}
