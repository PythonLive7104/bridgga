import { withSocial } from "@/lib/seo";
import type { Metadata } from "next";

import { Clause, LegalPage } from "@/components/marketing/legal-page";
import { SITE_NAME } from "@/lib/site";

export const metadata: Metadata = withSocial({
  title: "Acceptable use policy",
  description: "What Bridgga may and may not be used for, and how abuse is handled.",
  alternates: { canonical: "/acceptable-use" },
});

export default function AcceptableUsePage() {
  return (
    <LegalPage
      title="Acceptable use policy"
      updated="2026-12-06"
      intro={`${SITE_NAME} sends email on behalf of its customers, so one customer's behaviour affects everyone's deliverability. These rules protect recipients, other customers and the service.`}
    >
      <Clause title="You must not">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            Send spam: bulk messages to people with no plausible business reason to hear
            from you.
          </li>
          <li>
            Contact anyone who has opted out, replied asking to stop, or complained.
          </li>
          <li>
            Hide who you are, use a misleading subject or sender, or leave out your postal
            address or an unsubscribe route.
          </li>
          <li>
            Upload data you have no right to use, including purchased lists of unclear
            origin, or scrape sites against their terms.
          </li>
          <li>
            Send phishing, malware, fraud, adult content, or content that threatens,
            harasses or discriminates.
          </li>
          <li>
            Offer illegal products or services, or run schemes such as pyramid or
            advance-fee offers.
          </li>
          <li>
            Probe, overload or bypass the service’s security, limits or other customers’
            data.
          </li>
        </ul>
      </Clause>

      <Clause title="What the product enforces">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            A pre-launch check blocks campaigns with no postal address, suppressed
            recipients, or missing regional requirements.
          </li>
          <li>
            Opt-outs, replies asking to stop and complaints add the address to a
            suppression list automatically.
          </li>
          <li>
            Sending is rate-limited per mailbox and ramps up gradually on new mailboxes.
          </li>
          <li>
            High bounce or complaint rates raise a warning and can slow or pause sending.
            A machine may slow a customer down; a person decides whether to end their
            account.
          </li>
        </ul>
      </Clause>

      <Clause title="What happens if rules are broken">
        <p>
          We may pause campaigns or mailboxes, ask you to fix the problem, and, for
          serious or repeated breaches, suspend or end the account. Where the law
          requires, we may report illegal activity to the authorities.
        </p>
      </Clause>

      <Clause title="Reporting abuse">
        <p>
          If you received a message sent through {SITE_NAME} that broke these rules, use
          the unsubscribe link in it, or write to the contact address below with the
          message headers. We review every report.
        </p>
      </Clause>
    </LegalPage>
  );
}
