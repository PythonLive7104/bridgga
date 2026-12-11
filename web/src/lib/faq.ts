/**
 * The homepage's questions and answers.
 *
 * Kept here rather than inside the component because two things read them: the
 * visible FAQ section, and the FAQPage structured data that lets search and
 * answer engines quote them. One copy means the markup can never claim an
 * answer the page does not show.
 */
export interface FaqEntry {
  question: string;
  answer: string;
}

export const FAQ: FaqEntry[] = [
  {
    question: "What do I need before I start?",
    answer:
      "A website and something you sell to other businesses. We read the site, draft your ideal customer profile, and you correct it. No list to upload and no CRM to migrate first.",
  },
  {
    question: "Is this just a lead database?",
    answer:
      "No. A database answers 'who has an email address'. The harder question is which companies deserve your attention this week and why. That is what we score, explain and track through to revenue.",
  },
  {
    question: "How do you handle outreach compliance?",
    answer:
      "Unsubscribes suppress a person across your whole organization immediately and block re-enrolment. Email runs through your own verified domain with SPF, DKIM and DMARC guidance, and WhatsApp runs only on the official Business Platform.",
  },
  {
    question: "Does the AI ever send messages on its own?",
    answer:
      "Only if you turn that on, and only inside limits you set: an approved knowledge base, prohibited topics, escalation rules and rate limits, with every action in an audit log. The default is that AI drafts and you approve.",
  },
  {
    question: "Where does your data come from?",
    answer:
      "Licensed providers, public business information gathered lawfully, your own imports, and our own research. Every record keeps its source, the URL it came from and when it was collected, so you can check any claim we make.",
  },
  {
    question: "Why build this for African markets first?",
    answer:
      "Because fragmented company data, WhatsApp-first buyers, multiple currencies and cross-border complexity are design requirements here, not edge cases. Building for that produces a system that also works anywhere else.",
  },
];
