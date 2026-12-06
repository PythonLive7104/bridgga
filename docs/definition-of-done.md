# Definition of Done, walked item by item (PRD section 135, BUILD_PLAN 4.12)

Written 2026-12-05. Each of the 28 items is marked for what it actually is, with
the evidence. **Done** means built, tested, and reachable by a person without
running a command. **Partial** says exactly what is missing. Nothing here has been
checked against a real mailbox, a real AI model, a real calendar or Bachs's
sandbox; those are called out where they matter.

Evidence key: **E2E n** is a step in `backend/tests/test_e2e_journey.py`, which
drives the whole API from signup to revenue. It runs on the stub AI provider.

| # | Item | Status | Evidence and caveats |
|---|---|---|---|
| 1 | Register | Done | E2E 1; `/auth/signup`. Verification email needs the Resend key to arrive. |
| 2 | Create an organization | Done | E2E 2; `/onboarding`. |
| 3 | Enter their website | Done | E2E 3-4; `/company-profile`. |
| 4 | AI-generated company profile | Done on the stub | E2E 3-4. The real model's quality is unmeasured here; live tests exist and are skipped without a key. |
| 5 | Confirm or edit the profile | Done | `/company-profile` edits every field and confirms; `test_company_understanding.py`. Not part of the E2E. |
| 6 | Generate an ICP | Done | E2E 5; `/icp`. |
| 7 | Select a target country | Done | ICP countries (E2E 5) and `/markets` recommendations. |
| 8 | Search for prospects | **Partial** | Search, filters and saved searches work (E2E 6, `/prospects`). **There is no built-in source of prospects:** nothing fetches companies from an external database. A new workspace is empty until it **imports a list**, which had no screen until this step (`/prospects/import`, new). The seam for one was added 2026-12-06 (`/leads/discovery`, ADR 0030): a provider interface, limits, and a labelled sample provider. **No real provider is connected**, so this stays partial until one is contracted and legally reviewed. |
| 9 | View company intelligence | Done | `/prospects` detail and research panel. |
| 10 | See why a prospect is recommended | Done | Score panel with weights (`/prospects`). |
| 11 | View buying signals | Done | `/signals`, and the strongest signal on each prospect row. |
| 12 | Generate AI research | Done on the stub | E2E 7-8; sources and confidence are shown, not just prose. |
| 13 | Create personalized outreach | Done on the stub | E2E 9-10; every message is checked against the research it claims. |
| 14 | Connect an email account | Done for SMTP/IMAP | `/integrations`, with verify and the SPF/DKIM/DMARC check. **Gmail and Microsoft sign-in is built (2026-12-06, ADR 0031) but has never run against Google or Microsoft**, and stays hidden until their OAuth apps are registered. Never run against a real mailbox. |
| 15 | Launch a compliant campaign | Done | E2E 9-11; pre-launch panel blocks on missing postal address, suppression, region rules. |
| 16 | Receive replies | Done in code | E2E 12 (webhook and inbound parsing). The reply-sync job was **never scheduled until 4.10 added the beat schedule**; it is now. Untested against a live inbox. |
| 17 | Replies classified | Done on the stub | E2E 13; 44 labelled evaluation cases exist, but accuracy is only measurable with a real model. |
| 18 | Qualify a prospect | Done | E2E 14; qualification is a stage property, never a stage name. |
| 19 | Book a meeting | Done | E2E 15; public `/book/[slug]`. Google and Microsoft calendar sign-in is built (ADR 0032, busy times only) but has never run against either, and stays hidden until their OAuth apps are registered. |
| 20 | Create an opportunity | Done | E2E 14; `/pipeline`, `/opportunities`. |
| 21 | Mark a deal won | Done | E2E 16. |
| 22 | Record revenue | Done | E2E 17; `/revenue`, `/customers`. |
| 23 | Campaign's contribution to revenue | Done | E2E 18; unattributed revenue is shown as its own row, never as zero. |
| 24 | AI recommendation for improving acquisition | Done in code | `/advisor`; ADR 0029. Findings are counted from the workspace's own numbers by rules; a model only words them, and its wording is checked. Works with no model. The real model's wording has not been evaluated. |
| 25 | Export their data | Done | `/settings/data`; ADR 0027. |
| 26 | Manage opt-outs and suppression | Done | `/settings/suppression` (new screen; the API existed), the public unsubscribe page, automatic suppression from replies and complaints. |
| 27 | Manage billing | Built, **untested against Bachs** | `/billing`; ADR 0028. Needs the sandbox walk-through in `docs/deploy.md` before any live key. |
| 28 | Delete their account | Done | `/settings/data`: delete the workspace (14-day grace) or close your own login; ADR 0027. |

## What this means

**26 of 28 are done in the sense above, and 2 are partial or unverified. None is
missing.**

- **Partial:** 8, because a customer must bring their own prospect list.
- **Built but unproven against the outside world:** 14, 16, 19 (real mailbox and
  calendar), 27 (Bachs), and every AI-dependent item (4, 12, 13, 17) which has only
  run on the stub.

The honest reading of "if this flow works reliably, the platform has the core
product": the flow works end to end in tests, on stand-ins for every external
service. The remaining risk is not missing screens. It is the first contact with
real mail servers, a real model and a real payment provider, which no amount of
local testing replaces.

## Found while checking

- No scheduled jobs existed at all, so nothing would have run on a server
  (fixed in 4.10, ADR 0027).
- Plain API views were not tenant-scoped; two of mine leaked until a test caught
  it (fixed, with tests).
- The empty-prospects screen told people to "import a list" with nowhere to do it
  (fixed in this step).
- The Settings link in the sidebar led nowhere (fixed in 4.10).
