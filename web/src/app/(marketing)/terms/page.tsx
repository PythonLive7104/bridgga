import { withSocial } from "@/lib/seo";
import type { Metadata } from "next";

import { Clause, LegalPage } from "@/components/marketing/legal-page";
import { LEGAL_ENTITY, SITE_NAME } from "@/lib/site";

export const metadata: Metadata = withSocial({
  title: "Terms of service",
  description: "The agreement between you and Bridgga for using the product.",
  alternates: { canonical: "/terms" },
});

export default function TermsPage() {
  const who = LEGAL_ENTITY || SITE_NAME;
  return (
    <LegalPage
      title="Terms of service"
      updated="2026-12-06"
      intro={`These terms are the agreement between you and ${who} for using ${SITE_NAME}. By creating an account you accept them.`}
    >
      <Clause title="1. The service">
        <p>
          {SITE_NAME} helps businesses find prospects, research them, run outreach, track
          conversations and see which of that work turned into revenue. It is a tool: you
          decide who to contact and what to say.
        </p>
      </Clause>

      <Clause title="2. Your account">
        <p>
          You must give accurate details, keep your login secure, and are responsible for
          what happens under your account and for the people you invite. You must be able
          to form a binding contract for your business.
        </p>
      </Clause>

      <Clause title="3. What you may do">
        <p>
          You may use the service for lawful business outreach in line with our{" "}
          <a className="text-accent hover:underline" href="/acceptable-use">
            acceptable use policy
          </a>
          . You are responsible for having a lawful basis to contact the people you target
          and for following the marketing and data protection laws where they live.
        </p>
      </Clause>

      <Clause title="4. Your data">
        <p>
          You keep ownership of the data you put in. You give us the right to process it
          to provide the service, as described in our{" "}
          <a className="text-accent hover:underline" href="/privacy">
            privacy policy
          </a>
          . You can export it and delete it at any time.
        </p>
      </Clause>

      <Clause title="5. AI output">
        <p>
          Research, scores, recommendations and drafts are generated with AI and can be
          wrong. The product shows the evidence and confidence behind them and marks what
          it could not assess, but you must review anything before you rely on it or send
          it.
        </p>
      </Clause>

      <Clause title="6. Plans, payment and renewal">
        <p>
          Paid plans are billed in advance at the price shown when you subscribe. Plans
          renew each period until cancelled. If a renewal payment fails you have a grace
          period before the workspace is limited. Upgrades are prorated. Prices may change
          for future periods with notice.
        </p>
      </Clause>

      <Clause title="7. No guarantee of results">
        <p>
          We do not promise replies, meetings, customers or revenue. Results depend on
          your product, market, offer and execution.
        </p>
      </Clause>

      <Clause title="8. Suspension and ending">
        <p>
          You can cancel or delete your workspace at any time. We may suspend or end
          access if you break these terms, put the service or other people at risk, or do
          not pay. Where it is reasonable to do so we will warn you first and give you the
          chance to export your data.
        </p>
      </Clause>

      <Clause title="9. Availability and liability">
        <p>
          We work to keep the service running but provide it “as is”. To the extent the
          law allows, we are not liable for indirect or lost-profit losses, and our total
          liability for a claim is limited to what you paid us in the twelve months before
          it. Nothing here limits liability that cannot lawfully be limited.
        </p>
      </Clause>

      <Clause title="10. Changes, law and contact">
        <p>
          We may update these terms and will tell you about material changes. Continuing
          to use the service after a change means you accept it. These terms are governed
          by the laws of the country in which the company named below is registered, and
          its courts have jurisdiction, unless mandatory law says otherwise.
        </p>
      </Clause>
    </LegalPage>
  );
}
