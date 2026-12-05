# Bridgga — Build Process Plan

Derived from `prd.md` (AI Customer Acquisition OS, v1.0). Section references like **§32** point at PRD sections.

### Decisions log

| Date | Decision |
|---|---|
| 2026-10-10 | **`prd1.md` (v2.0) was reviewed and set aside.** It re-scoped the product to conversion diagnosis and demoted outbound. Owner's decision: stay on `prd.md` and finish Phase 3. Review notes are in the session record if the pivot is revisited. |
| 2026-10-10 | **Bridgga will not handle website-visitor data.** No tracking snippet, no event ingestion, no visitor identifiers. This rules out v2.0's funnel measurement as specified, and rules it out for any future feature too. If funnel numbers are ever needed, they come as daily totals read from the customer's own analytics tool, which stays the only holder of visitor-level data. |
| 2026-10-10 | **Prospect discovery, the signal engine and opportunity scoring stay in active development.** v2.0 would have frozen them. |
| 2026-10-11 | **Three rules added to `prd.md` as §8.8, §8.9 and §8.10.** §8.8 makes "qualified opportunities and paying customers, never emails sent" binding on the product's own screens. §8.9 makes evidence, confidence and explicit un-assessed marks mandatory wherever an AI claim appears. §8.10 makes campaign experiments a core feature. **§8.10 reorders the build**: see 3.3b below. §8.8 and §8.9 were already the PRD's position and are largely built; §8.10 was neither. |

### Progress

Phases 0, 1, 2 and 3 are complete, and **Phase 4 is most of the way**: 4.1 (reply classification), 4.2 (the CRM), 4.3 (meetings), 4.4/4.5 (the revenue chain and attribution), 4.6 (analytics and the dashboards) and 4.11 (§107's end-to-end journey) are done. **Gate U's two code blockers are now done too** — a per-organization AI spend cap and the mailbox connection screen — which leaves hosting with a real domain and TLS as the only thing between this and an outside tester. That needs an account and a card. **4.9 (notifications) is done** — six of the eight §73 events, in-app and email via Resend, per person; campaign completion and credits-low are deliberately not offered (ADR 0026). **4.10 (export and deletion) is done too**, and building it found that no beat schedule existed at all, so nothing would have run on a server — now fixed ([ADR 0027](docs/adr/0027-an-export-is-an-allow-list.md)); per-table retention policies (§120) are not built. **4.8 (billing with Bachs) is built but untested against Bachs itself** — subscriptions, upgrades with proration, downgrades, cancellation, renewal, grace and lapse, receipts ([ADR 0028](docs/adr/0028-a-confirmation-is-checked-against-the-request.md)); a sandbox walk-through is required before any live key. **4.12 (the §135 walk) is done** — [docs/definition-of-done.md](docs/definition-of-done.md): 25 of 28 done, item 8 partial (no built-in prospect source; import screen added), item 24 not built. **4.7 (the growth advisor) is done** ([ADR 0029](docs/adr/0029-the-advisor-counts-and-the-model-only-words-it.md)), so every §135 item now has code behind it and none of them blocks a thorough test. 1561 tests on SQLite, 24 live — no step should lower that.

Before Phase 4, **Gate U** is worth doing: nothing is deployed, so no outside user can reach any of this, and Phase 3's own exit gate needs a publicly reachable webhook URL.

See **Gate U** below for when outside users can test this. The answer is not a phase: it is a deploy and a spend cap.

**§8.10 inserts a step.** Campaign experiments have to be captured now, not reported later: which offer a prospect received is unrecoverable if it was never stored, so every campaign that runs before this exists is permanently unanalysable. It lands as **3.3h** before 3.4, because 3.4 is the personalisation agent and a message variant is exactly the thing 3.4 produces.

| Step | Work | Done when |
|---|---|---|
| 3.3h | `Segment`, `Offer` and message `Variant` recorded on every `Message` at plan time. Assignment is deterministic from the enrolment, so a re-plan cannot move somebody between arms. Outcome fields left null and joined in Phase 4 — **capture ships now, attribution ships with the CRM** (§8.10 permits the split, and only in that direction). A `directional` flag computed from the sample size, never chosen | A message can say which segment, offer and variant it belonged to, and two campaigns' arms can be compared on reply rate with the directional label computed |

   **Done.** 30 tests, [ADR 0014](docs/adr/0014-arms-are-derived-not-drawn.md). Arms are a pure function of the enrolment's `public_id` — not `random` (a person would get variant A of step one and variant B of step two, and every row would look fine), and not Python's `hash()` (salted per process, so it would be stable in CI and inconsistent across four workers). The dimension name is part of the hash key, or the offer and variant splits would be perfectly correlated and neither readable alone.

   `OUTCOME_SOURCES` is the list of what is still owed: replies need 3.8, qualified needs §44, demos need §45, paid needs §46. Until each lands the report says **unavailable and names the phase**, never zero — a column of zeros reads as "nobody replied" when it means "we were not listening". `ranked()` never sorts by volume, and `summarise()` leads with the caveat when every arm is under 30 messages, because §8.8's reasoning about prominence applies to the first clause of a sentence as much as to a dashboard tile.

   Two guards: a dimension with messages against it cannot be deleted (the messages would survive as unattributable), and a variant cannot be added once messages exist for that step (the new arm would be exposed to a different week and warmup state).

Phase 3.3 has no API or UI. Campaigns are reachable from the shell and the scheduler only. The surface lands with **3.5**, the pre-launch panel, which is where §36's estimates belong; `services.estimate()` already returns them.

**Frontend direction:** explee.com-class craft (minimal chrome, outcome-led hero, animated pipeline demo, metric-bearing proof, transparent unit pricing) applied to this PRD's own positioning. See Part C.

---

## Part A — Decisions to lock before any code

Do not start Phase 1 until these are answered in writing. Each is expensive to reverse.

| # | Decision | Recommendation | Why |
|---|---|---|---|
| A1 | One frontend or two? | **One Next.js 15 app** with route groups `(marketing)` and `(app)` | PRD wants SSG/SSR for SEO (§19) *and* a React dashboard (§114). One app = one design system, one deploy, no duplicated auth. |
| A2 | Frontend stack | Next.js 15 App Router, TypeScript, Tailwind v4, shadcn/ui primitives, TanStack Query, Zustand for light client state, next-intl, Recharts, Framer Motion | Covers every §114 component. next-intl satisfies "translation keys, not hardcoded text" (§113) from day one. |
| A3 | Backend stack | Django 5.x + DRF, PostgreSQL 16, Redis 7, Celery + beat, S3-compatible storage via django-storages, drf-spectacular to a generated TS client | Matches the PRD header. A generated client kills frontend/backend drift. |
| A4 | Auth implementation | **django-allauth headless** + HttpOnly same-site session cookies | One library covers email/password, verification, reset, Google, Microsoft, magic link, TOTP MFA — all of §23. Cookies beat localStorage JWTs for XSS. |
| A5 | Tenancy model | Shared schema; `organization_id` + `workspace_id` FK on every tenant row, enforced by a base model, a manager, and a DRF mixin. Postgres RLS later if enterprise demands it | §65 asks for tenant-aware querysets and tests, not separate schemas. |
| A6 | Content source of truth | Django `content` app (fields per §86) served to Next.js via ISR | Lets non-engineers edit later; avoids a second CMS bill. MDX only for engineering docs. |
| A7 | Monorepo layout | See below | |
| A8 | Brand name + domain | Decide now — §133 leaves it open | Blocks DNS, SPF/DKIM, OAuth app registration, and payment KYC. |

```text
bridgga/
├─ backend/
│  ├─ config/                 # split settings, celery.py, urls, asgi
│  ├─ apps/                   # per §79
│  │  ├─ accounts/ organizations/ billing/
│  │  ├─ companies/ contacts/ leads/ intelligence/ signals/
│  │  ├─ campaigns/ messaging/ conversations/
│  │  ├─ crm/ opportunities/ analytics/
│  │  ├─ ai/ integrations/ notifications/ compliance/ content/
│  │  └─ api/                 # v1 routers only; logic lives in services.py
│  └─ pyproject.toml
├─ web/                       # Next.js: (marketing) + (app) route groups
├─ packages/ui/               # design tokens + shared components
├─ infra/                     # docker-compose, Dockerfiles, deploy
└─ docs/
```

### Long-lead items — start on day 1, they gate later phases

Multi-day to multi-week external approvals. Starting them in the phase that needs them will stall the build.

1. **Amazon SES production access** (sandbox to prod review), and/or SendGrid/Postmark.
2. **Meta WhatsApp Business Platform** app, business verification, message-template approval (§40). Weeks, not days.
3. **Paystack and Flutterwave** merchant accounts + KYC; Stripe for international (§67).
4. **Google Cloud and Microsoft Entra OAuth apps**, including Gmail/Calendar and Graph scopes — restricted scopes need a verification process.
5. **Licensed data-provider contracts** (§84) — review usage rights before writing a single enrichment call.
6. **Legal review** of large-scale personal-data enrichment (§62 states this is required before production), plus privacy policy, AUP, and DPA drafts.

---

## Part B — The build process

Seven phases. Each has an **exit gate**; do not advance until it passes.

### Phase 0 — Validation (manual, 2–3 weeks, no platform code)

PRD §127 is explicit: prove the workflow by hand first.

1. Pick the vertical: African B2B tech — SaaS, cybersecurity, fintech infra, logistics software, dev tools, agencies (§128).
2. Use TryNoBot as design-partner zero (§95). Recruit 5–10 external design partners.
3. By hand: write one ICP, source 50 prospects, research each, write a reason-to-contact, send personalized outreach, log every reply, meeting, and outcome.
4. Record which fields you actually used to make each decision. **Those columns are your real data model** — they will differ from the PRD's guess, and the PRD's guess should lose.
5. Note every task repeated more than five times. Those are the only things worth automating first.

**Exit gate:** one written ICP, 50 prospects each with an evidence-backed reason-to-contact, at least 3 meaningful replies, and a list of repeated manual tasks ranked by time spent.

---

### Phase 1 — Foundation

| Step | Work |
|---|---|
| 1.1 | `git init`; monorepo scaffold; pnpm workspace; `uv` or Poetry; pre-commit (ruff, black, mypy, eslint, prettier) |
| 1.2 | `infra/docker-compose.yml`: postgres, redis, backend, worker, beat, web, flower, mailhog, object storage. See [ADR 0007](docs/adr/0007-containers.md) — MinIO was dropped for SeaweedFS |
| 1.3 | Django config: split settings, env parsing, structlog JSON logging, Sentry, health endpoints |
| 1.4 | `accounts`: custom User, UUID public IDs (§80). `organizations`: Organization, Workspace, Membership, the five roles (§66) |
| 1.5 | **Tenancy primitives**: `TenantOwnedModel`, tenant-scoped manager, request-scoped org resolver, `TenantScopedViewSet`, object-level permission classes |
| 1.6 | `test_tenant_isolation.py` — a parameterized test walking every registered tenant model, asserting org B cannot read, write, or enumerate org A's rows. Write it now; it stays green forever |
| 1.7 | Auth: allauth headless — password, verification, reset, Google, Microsoft, magic link, TOTP MFA (§23) |
| 1.8 | `audit`: AuditLog + decorator; wire the §111 action list as handlers are built |
| 1.9 | API skeleton: `/api/v1/`, drf-spectacular schema, cursor pagination, filter backends, throttling, uniform error envelope, idempotency keys (§53) |
| 1.10 | Celery: queues `default / crawl / enrich / ai / send / analytics`, retry and backoff policy, dead-letter handling, beat schedule, Flower |
| 1.11 | Frontend: Next.js app, design tokens, the §114 primitive set, auth screens, app shell and sidebar exactly per §115, generated TS client wired to TanStack Query |
| 1.12 | Billing *foundation only*: Plan, Subscription, CreditBalance, UsageRecord models plus a provider interface. No checkout yet |
| 1.13 | CI/CD: GitHub Actions (lint, typecheck, test, `makemigrations --check`, build), staging deploy, branch protection |

**Exit gate:** a new user signs up with MFA, creates an organization and workspace, invites a teammate with a role, and lands on an empty dashboard. Tenant-isolation suite green. OpenAPI client generates clean.

---

### Phase 2 — Intelligence

This is the product's actual differentiator (§101). Build it carefully.

1. **Hardened crawler** (§109) — build this *before* anything that fetches a URL. Validate scheme; resolve DNS and reject private, loopback, link-local, and cloud-metadata ranges *after* resolution; cap redirects; enforce timeout and response-size limits; strip scripts; run on an isolated `crawl` queue with its own egress rules. Add the SSRF tests from §108.
2. **AI layer** (§56–59): `AIProvider` abstraction (OpenAI / Anthropic / Gemini / local), prompt registry with version pinning, Pydantic output schemas with validate-and-retry, an `AIJob` + `AIUsage` ledger (org, user, feature, model, tokens, cost), a model-routing table (cheap models for classification and extraction, strong models for research and strategy), and an **evidence object** (`source`, `source_url`, `retrieved_at`, `confidence`) that every claim must carry (§58).
3. **Eval harness before agents**: fixture datasets, schema-validity tests, hallucination tests, prompt-regression tests (§106). An agent without an eval set is unshippable.
4. `CompanyUnderstandingAgent` to an editable `CompanyProfile` (§26). Every AI field editable.
5. `ICPAgent` to an `ICP` (company profile, buyer profile, pain signals) with a full manual-edit UI (§27).
6. `MarketRecommendationAgent` plus seeded `CountryProfile` records for the ten launch countries and the §72 currencies, each recommendation carrying its reasoning (§28, §71).
7. Data model: Company, Person, CompanyTechnology, CompanyEvent, Lead, LeadSource — with provenance on every record (§61) and contact-quality statuses (§60).
8. Import pipeline: CSV/XLSX/API to dedupe to validate to enrich to score (§51).
9. **Prospect discovery**: Postgres FTS, trigram, and composite indexes across the §29 filter set; saved searches; prospect table with the §117 columns and actions. Target under 2s (§103).
10. **Signal engine** (§33): `LeadSignal` with type, source, timestamp, confidence, evidence, staleness. First detectors: hiring pages, funding news, website diffing, tech-stack change, new pages and pricing changes.
11. **Opportunity score** (§32): configurable weights, a stored component breakdown, and an explainability payload rendered per §119.
12. `ResearchAgent` (§34): summary, why-they-may-buy, suggested approach, personalization points, confidence, evidence.
13. **"Why contact this company?"** (§35) — the highest-leverage string in the product. Evidence-linked, never a free-text LLM flourish.
14. **Website Sales Audit** (§49) — ship it here; it doubles as the flagship free tool in Phase 6.
15. Onboarding wizard steps 1–5 (§25).

**Exit gate:** enter a website, get an editable company profile, generate an ICP, pick a country, search, and receive scored prospects each carrying signals, evidence, and a reason-to-contact a human agrees with. Then compare against Phase 0's hand-built list: **does the machine find prospects as good as the ones you found by hand?** If not, stop and fix targeting before building outreach.

---

### Phase 3 — Acquisition

1. **Compliance core first** (§62–63): SuppressionEntry, a mandatory suppression check in the send path that cannot be bypassed, unsubscribe tokens and landing page, consent records, regional policy config. Before the first message can be sent, not after.
2. Mailbox connections: Gmail OAuth, Microsoft Graph, generic SMTP/IMAP, SES/SendGrid/Mailgun/Postmark (§39). Domain verification plus an SPF/DKIM/DMARC checker with guidance.
3. Campaign, Sequence, and Message models (§36); scheduler with per-mailbox rate limits, warmup ramp, sending windows, recipient-timezone awareness. **Current work**, in seven steps:

   | Step | Work | Done when |
   |---|---|---|
   | 3.3a | `Campaign` and `Sequence` models with the §36 field set; draft → scheduled → running → paused → completed/stopped lifecycle | A campaign can be drafted and its steps ordered |
   | 3.3b | `Enrollment` — who is in a campaign, which step they are on, why they left. Re-enrolment blocked, per the Phase 3 exit gate | The same person cannot be enrolled twice, and an unsubscribe ends the enrolment |
   | 3.3c | `Message` — one row per planned send, created before sending, not after. **Unique on (enrolment, sequence step)**, so a duplicate send is impossible by schema rather than by care | Two schedulers running at once cannot send the same follow-up twice |
   | 3.3d | Scheduler: due selection under row locks; per-mailbox daily and hourly caps counted from `Message` rows; 3.2's warmup ramp and sending window | A mailbox at its cap stops, and the messages it skipped stay planned rather than being lost |
   | 3.3e | Recipient-timezone targeting. The mailbox window is the hard limit (it protects the sending domain); the recipient's local business hours are the target inside it. When both cannot hold, the mailbox wins and the reason is recorded | A Lagos recipient and a London mailbox produce a send time that is defensible, and says which rule bent |
   | 3.3f | Celery task on the `send` queue plus a beat entry, calling `delivery.send_message` — the single send door from 3.2. Nothing else may send | The architecture test in `test_compliance.py` still passes |
   | 3.3g | Tests, plus an ADR for the timezone conflict rule in 3.3e | Suite green on SQLite and Postgres |

   **Done.** 54 tests. Verification against the TryNoBot workspace found four defects no unit test had:

   | Found | Fix |
   |---|---|
   | `plan_next` planned step 2 before step 1 had been sent, so a single beat tick would plan a whole sequence and anchor every delay to the enrolment date | One message outstanding per enrolment at a time |
   | A failed send got no timestamp, so the allowance counted it as free — the opposite of true | Split `attempted_at` from `sent_at`; the allowance counts attempts |
   | `delivery.send_message` re-read the wall clock, so a message approved at 17:59:59 raised at 18:00:00 — and the exception escaped the pass, taking every remaining message with it | One clock passed through; a mid-pass refusal is held, not raised |
   | **Two campaigns emailed the same two people twice in one morning.** Every test passed: nothing is duplicated *within* a campaign, which is all `unique(campaign, person)` can see | `person_verdict()` — a 48h floor between messages to one person across every campaign. See ADR 0013's addendum |

   Two ordering decisions came out of the same verification: suppression is asked before the frequency hold, because "never again" outranks "not yet"; and a campaign that has written messages cannot be deleted, because those messages are the §62 record of what was sent.

   The 3.3e rule is [ADR 0013](docs/adr/0013-two-clocks-and-the-mailbox-wins.md): the mailbox window is a hard constraint, the recipient's local hours a preference, and giving up the preference is always recorded on the message.
4. `PersonalizationAgent` plus approval modes and sample-message preview. **Done.** 34 tests plus 3 live-model tests.

   The agent is **not allowed to know anything**. It is given the seller's profile, the *already verified* reason-to-contact from 2.13, the *already verified* personalization points, the recipient's record, the offer, and the salesperson's template as a shape to follow. It may argue about the seller's product, because the seller is the authority there. It may not introduce one new fact about the prospect — and `build_material()` is the definition of truth that `verify()` checks against, so anything added to it widens what the agent may assert.

   `PersonalizedMessage` splits the message so it can be checked: `opening` is the only field permitted to claim anything about the recipient, and `body`/`call_to_action` describe the seller's own offer. Five rejections, in order of how badly they land on a real person: a fabricated supporting quote (one is enough to lose the whole message — a model that invents its own evidence has made the grounding check agree with it), an opening with no surviving quote, an invented number, a claimed relationship that never existed, and template leakage.

   **A rejected message falls back to the template**, which a human wrote, with the reason recorded on `Message.personalization_note`. A campaign that halts over one bad sentence is worse than one that sends the copy its owner authored.

   `PersonalizeMode` defaults to `FIRST_STEP`: personalisation is one paid call per *message*, so a three-step sequence to four hundred people is twelve hundred calls. The opening has to survive a stranger's two-second judgement; a follow-up is read in the context of the first and works better short. `estimate()` now reports the §36 AI cost before launch, and `preview()` writes real samples from real enrolments without creating any `Message` rows.

   **Measured against the live model**: `gpt-5-mini` at roughly **$0.0015 per message**, so a 400-prospect campaign on `FIRST_STEP` costs about **$0.60** and on `EVERY_STEP` about $1.80 for three steps. Restraint confirmed: given a prospect with nothing notable, the model left the opening empty and wrote "No specific recent activity... was provided", which is the correct answer and the one a stub cannot have an opinion about.

   The live run also found a flaw no unit test would have: the platform wrote "Hi Kwame," and the model opened with "Kwame, I saw you are hiring...", so the message said his name twice in two lines — grounded, truthful, and obviously machine-made to the one person who mattered. Prompt v2 says the greeting is added by the platform, and `strip_salutation()` is the belt to that braces, because a prompt instruction is a request.
5. **Pre-launch panel** (§36): estimated audience, estimated AI cost, message volume, compliance warnings, sample messages. Launch is explicitly human-approved (§8.4). **Done.** 24 tests, plus the campaign API and the first campaign screens.

   **The panel is not advisory.** The same checks that render the page gate `launch()`, and there is no flag to skip them — the way past a blocking note is to change the fact it describes. A panel that says "you may not email these 41 people" beside a working button is a panel nobody reads twice.

   Blocking and warning are different claims, and the line is not severity but whose problem it is. Blocked: nothing enrolled or written; recipients in a consent-required country with none on record; no postal address while the audience includes the US or Canada. Warned: SPF that does not name the sender, a mailbox still warming up, an audience that takes three weeks to work through. `CAMPAIGN_LAUNCH` is its own capability, so a sales rep can read a campaign and cannot send it.

   **This is the only place consent is enforced.** The 3.1 guard checks suppression, which is a fact about one address; consent is a judgement about a jurisdiction and an audience, and this is where it can be put in front of someone who can act on it.

   Three real gaps closed on the way, all found against the workspace rather than by a test:

   | Found | Fix |
   |---|---|
   | `delivery.send_message` accepted a `postal_address` that **nothing ever supplied**, so the footer omitted it on every message — a CAN-SPAM and CASL requirement | `Organization.postal_address`, passed by the scheduler, and a blocking note when it is missing and the audience needs it |
   | `build_material()` read `LeadSignal.summary`, a field that does not exist. Every test company had no signals, so the branch never ran until it met a real workspace | Reads `title` and `description`; a test now creates a signal |
   | A French prospect blocked a launch with "no policy is configured for FR" while an EU row sat right there | `EU_MEMBER_STATES` maps a member state onto the EU policy. Membership is a fact; writing a national policy from memory would not be |

   **Known gap, and deliberately not filled by guesswork:** 5 of the 13 launch markets with a `CountryProfile` have no `RegionalPolicy` — **UG, TZ, RW, SN, CI**. Campaigns to them are blocked with "no sending policy is configured for that market", which is the correct fail-closed behaviour and an honest message. Filling them is legal research, not code, and inventing the law would be worse than the gap. It belongs with the §62 legal review in the long-lead list.
6. AI Campaign Planner — natural language in, draft campaign out, approval required (§37). **Done.** 30 tests plus 4 live-model tests, [ADR 0015](docs/adr/0015-the-planner-proposes-filters-not-companies.md).

   **The planner proposes filters; the database finds the companies.** §37 literally asks it to generate "target companies" and "decision makers", and that is the one thing it must not do. A model produces eight plausible Nigerian fintech names in a second — some acquired, some renamed, some never real, none in the customer's workspace — and the output is indistinguishable from research, which is why somebody would email them. `PlanTargeting` has no field a company name could go in, and `verify()` rejects any plan whose prose contains an address or a domain, because the prompt forbidding it is only a request.

   The audience is a `COUNT` against the customer's own records — the one number on the plan that is a fact. It runs twice, with and without the timing signals, so "nothing matches this" and "things match but none has the trigger" can be told apart: the first needs discovery or an import, the second needs patience or a wider filter.

   Two steps on purpose: `POST /campaigns/plan` creates nothing, `POST /campaigns/plan/accept` turns an **edited** plan into a draft with no mailbox and nobody enrolled. §37's last line is "user must approve before launch", and 3.5's panel still stands between that draft and a message. Advanced tier at **$0.033 per plan**, which is justified by running a handful of times per customer rather than per prospect.

   Against the live model it named no companies, and its `assumptions` caught a contradiction planted in the brief: told "AI chat agent" while TryNoBot's stored profile says bot and fraud detection, it planned the real product and said why. Two findings in the test infrastructure as well — the stub's placeholder builder ignored `min_length` and `ge`, so any schema with a required list or a bounded int produced a pydantic error naming the schema rather than the cause.
7. Delivery plus provider webhook ingestion: bounces, complaints, opens; sender-reputation monitoring. **Done.** 42 tests, [ADR 0016](docs/adr/0016-a-webhook-can-suppress-anybody.md).

   **The webhook endpoint can remove any address from a customer's reachable audience** — silently, from a public URL, with no login, and permanently, because `COMPLAINED` is in `PERMANENT_REASONS`. So signature verification is not hardening around the feature, it is the feature's correctness condition, and §108 names spoofing as a required test.

   Six decisions, all in ADR 0016: the URL is **per mailbox** (a shared `/webhooks/resend` would receive every tenant's events and share one secret across them); **no stored secret means no processing**, with no grace period; the **raw body is verified before it is parsed**; replays are refused on a five-minute window; **every refusal is byte-identical**, or the endpoint is an oracle for which tokens exist; and **SES refuses rather than half-verifying**, because SNS fetches its signing certificate from a URL inside the payload and that is the SSRF surface §109 exists to close.

   Idempotency covers two different failures: the provider sending again (a unique constraint on the provider's event id, with a content `fingerprint()` for providers that send none), and us crashing after storing and before acting (`applied_at`). A duplicate returns **200** — an error would make the provider retry it forever.

   `bounced_total` and `complained_total` were columns nothing wrote to, so `reputation_warning` was arithmetic over zeroes. They are now **counted, not incremented** — a `COUNT` over stored events, per recipient rather than per event, because one address bouncing three times is one bad address. An unclear bounce is treated as **soft**: a wrong soft costs a retry, a wrong hard costs a buyer forever.

   **Opens are recorded and never an outcome**, and no tracking pixel is injected — only provider-reported opens are ingested, since adding invisible tracking to a customer's recipients is not a decision this product should make for them.

   Verified over real HTTP: five spoofing attempts (unsigned, forged, hour-old replay, body swapped after signing, guessed token) all returned an identical 400 with zero events and zero suppressions; a genuine hard bounce suppressed the address, marked the person, moved the counter, and the 3.1 guard then refused to send to them.

   Two test-infrastructure findings as well. `workday()` rounded *down* to the hour, so run during business hours it returned a moment already past and six scheduler tests failed — it had only ever been run outside those hours. And DRF throttle state lives in the cache and outlived a test, so a suite that hammers an anonymous endpoint spent the burst allowance and the *next* file got 429s; `_clear_throttles` in `conftest.py` removes that whole class of order-dependent failure.
8. Reply sync (Gmail / Graph / IMAP / inbound webhooks), thread matching, `Conversation` model. **Done.** 64 tests, [ADR 0017](docs/adr/0017-a-reply-is-not-whatever-arrives.md).

   Three things make this harder than it sounds, and each has a wrong answer that looks right in testing.

   **Everything that arrives looks like a reply.** An out-of-office, a bounce delivered as mail, a list digest and a genuine answer all land in the same folder. `is_human` is what separates them: a machine message never stops a sequence and never puts a thread in "needs a response", but it *is* stored — "back on the 14th" is worth knowing. Headers are checked before the subject, because a human can genuinely write "I am out of the office next week" and a header cannot be written by accident.

   **Every reply contains our own footer**, which says "To stop receiving these". A keyword check against the whole body matches *every reply we ever receive* and would suppress somebody for writing "sure, happy to talk". So the opt-out check reads `new_text` — quoted history and signature stripped — and only its **first paragraph**, because quote-stripping will eventually meet a client nobody has seen. Two layers, because a false opt-out loses a prospect silently and a missed one is a compliance failure.

   **Threading is sometimes a guess.** Four strategies recorded in descending certainty, and **only a certain match stops a sequence**: a wrong stop drops somebody out of a campaign invisibly, while a missed stop is one extra follow-up that is visible and recoverable.

   To make exact threading possible at all, `Message.rfc_message_id` is now chosen at **plan time** from the row's own `public_id` and handed to the provider. Relying on the id the provider returns leaves a gap: a worker that dies between the send succeeding and the id being saved has put a message in somebody's inbox whose answer we can never recognise. That exposed a latent bug — `message[key] = value` on a Python `EmailMessage` *appends*, so supplying a `Message-ID` through the existing header loop produced two of them, which is malformed and rejected by some servers.

   A conversation is keyed on `(person, mailbox)`, not the campaign: somebody emailed by two campaigns who answers once has had one conversation with the business. IMAP opens the folder **read-only** (the mailbox may be one a human reads by hand), the cursor is derived from the newest stored reply rather than a stored pointer, and Gmail/Graph refuse with a message naming the IMAP route that works today.

   One xfailing test records what keyword matching cannot do: *"How does your unsubscribe handling work for our own campaigns?"* is indistinguishable from a request, and §42's classification agent in 4.1 is where that gets resolved.

   Verified against the workspace with a reply quoting the real footer back: threaded exactly, **not** read as an opt-out, reduced to the one sentence the person wrote, enrolment moved to `replied`, follow-up cancelled. An out-of-office left its enrolment active. A "remove me" suppressed and the 3.1 guard then refused the address. The first reply re-delivered stored nothing.
9. **Unified Inbox** (§43) with AI summary, recommended response, CRM stage, next action. **Done.** 37 tests plus 3 live-model tests, [ADR 0018](docs/adr/0018-a-copy-button-not-a-send-button.md).

   §43 lists nine things. Six already existed; this built the summary, the recommended response and the next action, and reported the ninth honestly.

   **The draft reply gets a Copy button, not a Send button**, and there is no send endpoint behind the screen at all — a test asserts `send`, `reply`, `send-draft` and `send_reply` all 404. §8.4 keeps a human in the loop and §41 gates autonomous replying on an approved knowledge base, a communication policy and an audit log, which is Phase 7. A Send button would be a promise the backend cannot keep, and the kind of affordance somebody wires up later to "finish the feature".

   **A draft that promises anything is rejected whole**: a figure not in the thread or the seller's own description, a specific date or time, an attachment, a discount, a guarantee. Rejected rather than edited, because a reply with its promise deleted has a gap exactly where the recipient's question was. `commitments_avoided` is shown beside the draft, since a draft that withholds a price is only trustworthy if the salesperson can see it was withheld on purpose.

   **The CRM stage is reported as missing, not derived.** §44's nine stages are Phase 4.2 and `LeadStatus` has seven different ones; mapping them would produce a label that disagrees with the pipeline the moment one exists. Same pattern as 3.3h — `stage: None` plus the phase that will supply it.

   The brief is a **POST** and cached against the reply count, not a clock: a model call per page view would bill a customer for scrolling. **$0.0016 per brief**, and a viewer cannot trigger one.

   One gap closed on the way: a reply moved the enrolment and the conversation but left `Lead.status` at `enrolled`, so the inbox said somebody answered and the prospect list said they had not. Leads now move to `ENGAGED`, **only forward**, and never on an automatic reply.

   Verified against the workspace on a reply asking for a price *and* a start date, with our own footer quoted back: footer stripped, both commitments refused and named, six unknowns listed, confidence `low`, and a second brief request spent nothing.
10. Abuse prevention (§64): complaint-rate and volume thresholds to warn, throttle, pause campaign, review, suspend. **Done.** 43 tests, [ADR 0019](docs/adr/0019-a-machine-may-slow-you-down-not-end-you.md).

    §64 gives seven detections and six actions as two flat lists and never says which follows which, or which a machine may take alone. Those were the decisions.

    **A machine may slow a customer down; it may not end their business.** The line is reversibility, not severity: warn, throttle and pause are undone in one click, so a false positive costs a delay — while not acting on a 0.6% complaint rate costs a sending domain, and somebody else's too on a shared IP. Identity verification, review and suspension are recorded as *recommended* and a person decides. `apply()` raises on a human-only action with no user, so a future caller cannot suspend somebody by forgetting to pass a name.

    **Two thresholds for every rate, and the reason is sample size.** At fifty messages, 0.3% is one person — pausing on that would make the feature resented and then switched off. Warning uses Gmail's published rate with a floor of 50 sent; stopping needs 0.5% **and** 200 sent. Plus one absolute rule no rate can express: five complaints in 24 hours pauses sending whatever the percentage says, verified at 100,000 sent where the rate was 0.005%.

    **No detector decides whether something is spam.** A shortener, a punycode host, an IP URL, the `@` trick, a credential request, a bank impersonation — each is a fact. Urgency alone is deliberately *not* a finding, because "our pilot slots close within 24 hours" is an ordinary sentence; it counts only beside a link or a credential ask. A test pins ordinary sales copy producing nothing, and if it ever fails the detector has become a classifier.

    Content is checked **before launch**, because a link cannot become malicious later and a campaign stopped mid-flight has already delivered — critical blocks, serious warns, and variants are checked too. Rates run on a schedule and can stop something already running. Pausing happens at the level the problem is at: a complaint rate pauses one mailbox, not all of them, and an opt-out pattern **throttles** because the guard already blocks those sends.

    Every action records who took it — null for a machine — so "who stopped my campaign?" gets a name or a measurement rather than silence. Findings carry their evidence, do not flood (uniqueness on the condition, fingerprint excluding the numbers), close when the condition clears, and are kept when dismissed, because a detector that keeps being dismissed is a detector that is wrong.

    Undoing a pause restores `PENDING`, not `CONNECTED`: 3.2's rule is that a mailbox is connected only when something proved it.

---

## Phase 3 is complete

All ten items done, plus 3.3h. **1235 tests on SQLite, 1237 on Postgres, 17 live.**

**Exit gate** (Phase 3's own criterion): launch a small real campaign from a connected mailbox, see delivery and bounce events, receive a real reply in the Unified Inbox, and confirm an unsubscribe suppresses that person globally and blocks re-enrolment.

Every part has been exercised against the TryNoBot workspace with real provider payloads and real model calls, and the suppression path verified end to end over HTTP. **What has not happened is a send to a real mailbox**, because every prospect in the workspace is a `.example` address and the domain's SPF does not yet name its sender (3.2's finding, still open). Closing the gate needs: the SPF record fixed, one real recipient who has agreed to receive it, and the webhook URL reachable from the public internet — which is **Gate U**'s deploy.

**Exit gate:** launch a small real campaign from a connected mailbox, see delivery and bounce events, receive a real reply in the Unified Inbox, and confirm an unsubscribe suppresses that person globally and blocks re-enrollment.

---

### Gate U — when outside users can test this

Asked 2026-10-11, and worth stating as a gate because it is not any phase's exit criterion and would otherwise never arrive.

**The blocker is not a feature. Nothing is deployed.** `infra/` holds a local docker-compose and `ci.yml` has two jobs, `backend` and `frontend`, with no deploy step — Phase 1.13 listed "staging deploy" and it was not built. Until that exists, no external tester can reach the product at all.

| Needed | State |
|---|---|
| A hosted environment with a real domain and TLS | **absent — and now the only thing left.** Needs an account and a card |
| Per-organization AI spend cap | **done** — [ADR 0025](docs/adr/0025-a-cap-checked-after-the-call-is-a-receipt.md). 25 tests |
| The §89 dashboard funnel re-pointed, or hidden | **done** in 4.6 — every step is now reached, not reached, or unmeasurable, against real data |
| A mailbox connection screen | **done** — `/integrations`, with verify, the domain check and the webhook URL |

**The spend cap**, in short. Checked **before** the call, in `ai.runner` so
every agent is covered by one check rather than by each remembering — a test
asserts the check is still there, and fails loudly on the day somebody
refactors it out. It is a ceiling with a lip, not an exact one: an estimate
can be wrong, so spend stops *within one call* of the cap, and the payload
and the screen both say so. Four states rather than one nullable column —
explicitly unlimited, an override, the plan's quota, the default — because
the first draft crammed three meanings into a nullable integer and clearing
an override silently fell back to the plan. A new workspace is capped at $5
by default: a person evaluating the product will not meet it, a runaway
script will. Hitting it is a 402 naming the spend, the cap, the reset date
and who can raise it.

**The mailbox screen** separates *saved* from *connected*, because 3.2's rule
is that a mailbox is connected only once something proved it. It reports
three domain states rather than two — `unknown` means the DNS lookup did not
answer, which is not `fail`, and telling somebody their SPF is broken when a
query timed out sends them to rewrite a record that was fine. And it names
Gmail and Microsoft as not connectable, with the reason and the SMTP route
that works today, rather than leaving a gap in the provider list.

**What is already testable the moment it is hosted** — and it is the half worth feedback on, because the Phase 2 exit gate asks exactly this question: the free website audit with no signup, then signup → website → AI company profile → correct it → ICP → markets → scored prospects carrying signals, evidence and a reason to contact.

**What is now also testable**: launching a campaign end to end. 3.5 added the campaign list, the pre-launch panel and the launch, pause and stop actions; `/integrations` added the mailbox connection screen that was the missing step in front of them. A tester can get from signup to a sent campaign without anybody running `curl` for them.

**What still needs the deploy**: a publicly reachable webhook, so replies, bounces and bookings arrive on their own rather than being posted by hand — and the two OAuth integrations (Gmail and Microsoft mailboxes, Google and Microsoft calendars), which need a verified application at a public domain.

---

### Phase 4 — Sales and revenue (completes the MVP, §92)

1. `ReplyClassificationAgent` — the 12 labels in §42, with a labeled eval set and a confusion matrix in CI.

   **Done.** 50 tests, 7 more live, [ADR 0020](docs/adr/0020-a-label-sorts-an-inbox-it-does-not-decide.md). The prompt and schema already existed from Phase 1; what landed is the agent, the storage, the labeled set and the matrix.

   **A label sorts an inbox. It does not decide anything.** Everything that happens to a reply already happened before the classifier ran, and on facts: an opt-out matched in the text suppresses, a human reply matched to a Message-ID we generated stops the sequence, the lead moves to engaged. A reply arriving while the AI provider is down still does all three, with the label missing. Nothing routes on a label — `not_interested` does not retire a lead, `out_of_office` does not resume a sequence — because "no budget this quarter" is an objection or a decline depending on a reading, and the two readings disagree about whether a prospect is finished. Routing belongs behind §41's knowledge base, policy and audit trail, which is Phase 7.

   The one exception runs one way only: the model may **add** a suppression, never remove one. The deterministic detector matches seventeen phrases and `test_replies` carries a standing xfail for "how does your unsubscribe handling work" — a bare mention is indistinguishable from a request to a regex. A model reads "I would rather you did not write to me again" correctly, and a missed request is a compliance breach while an invented one costs one prospect.

   Two labels cost nothing: an automatic reply is `out_of_office` from its own headers, and a reply with no text of its own after quote stripping is `unclear` at high confidence. Classification runs on a worker off `transaction.on_commit`, on the `ai` queue rather than `send`, with a bounded sweep under it for the dispatches that get lost.

   **The matrix refuses to report accuracy it did not measure.** CI runs the harness against the stub, which answers with the first member of the enum — `interested` to all 43 labeled cases, for 9%. Printing that would be reporting a measurement nobody took (§8.9, [ADR 0009](docs/adr/0009-unmeasured-is-not-zero.md)), so `measures_accuracy` is false and recall, precision and the costly-confusion report are withheld rather than printed as zeros. What CI asserts instead is coverage, which is a property of the committed set and needs no model: every one of the twelve labels has at least three cases. Accuracy is gated in the live suite, per label, with `COSTLY_CONFUSIONS` empty. Four labels — `spam`, `angry`, `unclear`, `question` — had no case at all before this, so nothing would have caught the prompt getting worse at them.

2. CRM (§44): the default nine-stage pipeline, custom pipelines, kanban and table views, tasks, ownership.

   **Done.** 62 tests, [ADR 0021](docs/adr/0021-the-pipeline-is-not-a-list-of-everyone-emailed.md). New app `apps/pipeline`: `Pipeline`, `Stage`, `Opportunity`, `StageChange`, `Task`.

   **The pipeline is not a list of everyone emailed.** Two of §44's nine stage names — `New` and `Contacted` — describe exactly what a campaign does to four hundred people at a time, and the obvious build populates the board from the enrolment list. That is message volume wearing a sales word, which §8.8 forbids on the product's own screens: four hundred cards in New is a screen that looks like work and contains none. An opportunity is opened by a **fact** (somebody wrote back, established by the same header checks that stop a sequence) or by a **person**. `New` and `Contacted` look empty for campaign work and that is correct — they are for the deals that arrive another way. A reply lands at `Engaged`, short of qualification, because otherwise the headline metric would count anybody who answered an email.

   **No model moves a deal.** The §42 classifier can read a reply as `meeting_request`; it may not put the card in Meeting. ADR 0020 again — a stage is a decision with a forecast attached.

   **Meaning lives in the flags, not the name.** Nothing matches a stage by string: `kind` (open/won/lost) and `counts_as_qualified` carry it, so a team renaming "Won" to "Signed" breaks nothing. A pipeline that marks no stage as qualifying reports the metric **unavailable, not zero**. Qualification is stamped on first entry and never cleared, because an arm's historical result must not fall when somebody drags a card today — while the board still shows where the deal is now. Every move writes who and when, including the first, since a history starting at the second move cannot say how long a deal sat where it was created.

   Totals are **per currency and never added across them** (ADR 0005): 400,000 NGN plus 400 USD is not 400,400 of anything. An unsized deal is counted and named rather than treated as worth nothing.

   Three things that reported themselves as unbuilt now work: `briefing.crm_stage` returns a real stage instead of naming a phase; `experiments.available_outcomes()["qualified"]` flips live, closing the join §8.10 let 3.3h defer; and the Pipeline and Opportunities nav items lead somewhere.
3. Meetings (§45): Google Calendar, Microsoft Calendar, Calendly, Cal.com; booking links, availability, reminders, opportunity association.

   **Done.** 64 tests, [ADR 0022](docs/adr/0022-an-unchecked-slot-is-not-a-free-slot.md). New app `apps/meetings`: `CalendarConnection`, `BusyBlock`, `BookingLink`, `Meeting`, `MeetingReminder`. A public booking page at `/book/<slug>`, a `/meetings` screen, and webhook ingestion from Calendly and Cal.com.

   **An unchecked slot is not a free slot.** Double-booking is the cardinal failure of a booking tool — the customer looks incompetent, in front of a stranger, because of software. Three tiers of certainty and they are never conflated: a meeting we booked is certain, a busy block from a calendar synced within twelve hours is checked, and no calendar is **unknown**. A link with no calendar still offers the organiser's declared hours, because a tool that refuses until you connect one is a tool nobody uses — and every surface says which claim it is making. The conflict check runs twice, and the second is inside the booking transaction with the rows locked: a slot list is stale the moment it is drawn. Conflicts are scoped to the organiser, not the link, because somebody with three links has one diary. What was checked is stamped on the meeting, since it cannot be reconstructed later.

   **An outcome is never inferred from the clock.** When the end time passes the status becomes `awaiting_outcome`, not `held`: a no-show and a two-hour deep dive look identical to a timestamp, and a show rate built on that is fiction. It is the only status a machine writes and deliberately the one that asserts nothing. The screen reports show rate as **not measured** until somebody has answered.

   **A reminder goes through the one door.** Through `send_message` and the compliance guard like everything else, so a guest who unsubscribed and then booked does not get one — and the organiser is shown the block rather than left to assume it arrived. Reminders are rows with a unique constraint, because the sender runs every few minutes; one whose moment has already passed is not created at all.

   **Two of the four integrations say what is missing.** Google and Microsoft need an OAuth app registration at a public domain — 3.2's wall, still standing until Gate U deploys. They declare it rather than offering a button that redirects to an error page, and creating one is refused with the reason. `UnavailableProvider.busy()` raises instead of returning an empty list, because an empty list means "they are free". Calendly and Cal.com authenticate with a pasted token and push signed webhooks, so they work today; a connection with no webhook secret **fails closed**.

   `available_outcomes()["demo"]` is live, counting meetings booked. Only `paid` is left, now naming §46's revenue chain rather than a phase number.
4. The Opportunity to Deal to Customer to RevenueEvent chain (§80).
5. **Revenue attribution** (§46) — the campaign-to-revenue join that answers "which campaigns are generating money?"

   **4.4 and 4.5 done together.** 42 tests, [ADR 0023](docs/adr/0023-booked-is-not-received-and-unattributed-is-not-zero.md). New app `apps/revenue`: `Customer`, `Deal`, `RevenueEvent`, plus an attribution module and a `/revenue` and `/customers` screen.

   A revenue screen is the most consequential thing in this product, because its numbers get repeated. Every mistake available here is flattering, which is why they survive review — the total looks healthier, so nobody queries it. Four of them, avoided:

   **An estimate is not an agreement.** Winning a card does not create a deal; `sign()` requires an amount and never defaults to the opportunity's estimate. Both are kept and both are shown, so a team can see how their forecasting is doing. A won opportunity with no deal is shown as work owed.

   **An agreement is not money received.** `Deal.amount_minor` is booked, `RevenueEvent` is recognised, and nothing adds them — a signed annual contract is not this month's takings. An invoice is deliberately not recognised: it is a claim on somebody, and cash is cash. The ledger is append-only and a refund is a negative row, with a check constraint tying the sign to the kind because a mistyped sign turns money out into revenue.

   **Unattributed revenue is a row, not a silence and not a guess.** A table summing to less than the total implies the campaigns produced all of it; assigning the rest to the nearest campaign tells a customer to spend more on something that did not work. `accounts_for_everything` is the flag a screen reads before drawing a pie chart, and `chain_for()` names *where* the chain broke — no opportunity is a data-entry problem, no campaign is not. First touch, named in every report.

   **CAC is not computable here, so it is not claimed.** The only cost the platform sees is its own AI spend. A figure built on that and labelled CAC would be wrong by roughly the cost of a salesperson, in the flattering direction. So: `spend_per_customer` and `return_on_platform_spend`, with a `CostBasis` whose `complete` is permanently False and whose exclusion list travels with every figure. Ratios only within one currency.

   **The experiment report is complete.** All four outcome columns now have a live source — and `available_outcomes()` still checks each one, because an organization with no deals has no source and a zero would say "nothing converted".
6. Analytics aggregation jobs and dashboards (§47), dashboard layout per §116, campaign analytics per §118 with qualified opportunities and revenue given visual priority.

   **Done.** 38 tests, [ADR 0024](docs/adr/0024-a-metric-declares-what-it-may-claim.md). New app `apps/analytics`: a metric registry, §89's funnel, the §116 dashboard, §118's campaign view and a daily `MetricSnapshot`.

   **Every metric declares its own state** — measured, caveated or unavailable — and the type enforces it: a `Metric` that is unavailable *and* carries a value raises at construction, because those are opposite claims and a type that permits both permits the bug. Unavailable metrics stay in the payload with their reason; dropping them would make the screen look complete.

   **Three metrics §47 asks for are declined.** `visitors` by the 2026-10-10 decision, noted as *permanent, not pending*. `ltv` because it extrapolates and the product only knows a floor, offered separately under its own name. `proposals` because ADR 0021 made stage names the customer's — the first time a PRD requirement has been declined on the strength of an earlier ADR, which is the system working: 0021 traded a named metric for a renameable pipeline, and this is the bill arriving. Churn is unavailable until somebody existed who could have left; three customers signed this month is not a 0% churn rate.

   **Order is the contract.** `headline` holds outcomes, `diagnostics` holds volume and delivery, and the split is in the data rather than a stylesheet — a client rendering the fields in sequence gets §8.8's hierarchy for free, and one that reorders them has decided to.

   **The funnel is real.** Gate U's complaint was a static list of step names with nothing behind it. Each step is now reached, not reached, or unmeasurable; the unmeasurable first step is out of the denominator; and steps are back-filled from the furthest one reached *and marked as inferred*, because somebody who imported a list never "found" a prospect and hiding the inconsistency hides real information.

   **A snapshot is kept because it cannot be reconstructed**, and a metric with no source writes no row — so a gap in a series is a gap, and the API says not to join a line across it.
7. `GrowthAdvisorAgent` (§48): diagnosis, evidence, recommendations, expected impact.
8. Billing for real (§67–69): Paystack, Flutterwave, Stripe; plans, seats, usage, credits with pre-operation cost estimates, invoices, tax fields, upgrade/downgrade/cancel, dunning.
9. Notifications (§73) across email and in-app.
10. Data rights: async export (§122), account deletion flow (§121), configurable retention (§120).
11. **The critical E2E test (§107)** — signup through "revenue appears in analytics" — running in CI on every merge.

   **Done.** One test, eighteen steps, `tests/test_e2e_journey.py`, marked `e2e` and run in CI twice — once in the main suite and once on its own with `-x`, like the tenancy suite, so a failure in the chain is unmistakable in the log.

   **Why it exists when 1535 other tests pass** — and the honest answer, checked rather than assumed. Breaking a join deliberately (a reply-opened opportunity dropping its campaign) fails eight existing tests across `test_pipeline`, `test_revenue` and `test_analytics`. The service-level coverage is real.

   What it adds is the **API contract between the steps**, which nothing else walks end to end. Writing it surfaced four mismatches 1535 passing tests did not: the company analysis and the prospect research both answer 202 and do the work on a worker, so a client must read the result back; enrolling takes `person_ids` and the id a client holds comes from the prospect row's `contact`; the message list is cursor-paginated with no `count` while the prospect and conversation lists are page-numbered. None is a bug — each is something a client gets wrong first time, and nothing in CI would have noticed if one changed.

   So the assertions are about the **identity** of what flows through, not that each step returns 200: the opportunity's campaign is *the campaign created in step 9*, the meeting attaches to *that* opportunity, the revenue in analytics is *the amount recorded in step 17*. It also gives one named failure point — `step 'book the meeting' returned 400` rather than eight assertion errors in three files.

   Almost every step is an HTTP call, which puts serialisation, permissions and tenant scoping on the path too. Two have no API and say so where they happen: sending is a worker tick, and seeding the prospect pool stands in for discovery, which ranks with Postgres full-text search and is skipped on SQLite (ADR 0006) — the search API is still exercised against those rows. The booking step uses a second, sessionless client, because a booking link a stranger cannot open is not a booking link.

   Nothing real is contacted: the stub AI provider, a fake email provider, a replaced crawler. The test asserts that at the end, so a future change that starts spending money on every merge fails rather than bills.
12. Walk the 28-item Definition of Done (§135) as a literal checklist.

**Exit gate:** all 28 §135 items pass on staging, performed by someone who did not build the feature. The §107 E2E test is green in CI.

---

### Phase 5 — African advantage

1. WhatsApp Business Platform (§40): approved templates, inbound conversations, permitted outbound messages, opt-out handling, AI-assisted replies. Official API only — the PRD forbids unauthorized automation.
2. Country intelligence depth (§71): city-level clusters, industry density, business hubs, regulatory references.
3. Multi-currency throughout (§72) and local payment polish.
4. Channel-preference engine per country (§70), user-configurable.
5. French locale via next-intl plus locale-aware AI generation (§113); `/fr/`, `/fr-ci/`, `/fr-sn/` routing (§22).
6. Localized vertical playbooks.

---

### Phase 6 — Growth (marketing site, SEO, AEO)

1. `content` app with the §86 field set; ISR-rendered Next.js routes; editor preview mode.
2. The public IA per §11 — build pages that have real content, not the whole route list at once.
3. SEO infrastructure (§19): dynamic sitemaps, robots, canonicals, OpenGraph, breadcrumbs, redirect management, hreflang, 404s, noindex controls, and a Core Web Vitals budget enforced in CI via Lighthouse CI.
4. Structured data (§21) only where eligible.
5. AEO page template (§20): question heading, concise direct answer, supporting detail, examples and tables, author, published and updated dates, related questions.
6. The ten free tools (§17), each with a genuinely useful ungated result.
7. Country (§13), industry (§14), and use-case (§15) pages — **gated on real localized value**; the PRD twice forbids thin auto-generated localization.
8. Comparison pages (§16), including an honest `/compare/explee` that states where they are stronger.
9. Original research reports from lawful aggregated data (§18); case studies with verified metrics only (§88).
10. Trust Center (§76), Status page (§77), documentation (§78).

---

### Phase 7 — Scale

1. CRM integrations (§50): HubSpot, Salesforce, Pipedrive, Zoho, Close — OAuth, field mapping, conflict handling, retries, logs.
2. Public API and Developer Portal (§53–55): hashed API keys, rate limits, versioning, webhooks with signing secrets, idempotency, delivery logs; Python and JS SDKs.
3. AI Sales Agent Copilot then Autopilot (§41), gated on an approved knowledge base, communication policy, prohibited topics, escalation rules, rate limits, audit logs.
4. OpenSearch migration when Postgres search stops meeting the 2s target (§83).
5. Enterprise readiness (§123): SSO, SAML, SCIM, audit exports, custom retention, DPA, SLA.
6. Predictive intent and semantic company search (§93, Phase 3).

---

### Cross-cutting, every phase

- **Security testing** (§108): cross-tenant access, IDOR, privilege escalation, webhook spoofing, key leakage, prompt injection, malicious prospect content, SSRF, rate-limit bypass.
- **Observability** (§105): API errors, Celery failures, AI and provider failures, message and webhook failures, queue depth, database and Redis health.
- **Accessibility** (§112): WCAG 2.2 AA, keyboard navigation, focus indicators, reduced motion — in the component layer, not retrofitted.
- **Audit logging** (§111) wired as each sensitive action ships.
- **i18n keys** from the first component, even while English-only.
- **Product analytics** (§89): instrument the activation funnel early or you will have no baseline.

---

## Part C — Frontend design spec

### What to take from explee.com

Observed pattern on their homepage:

- Near-empty header: logo left, three nav items right (Products, Pricing, Sign in), one primary CTA. No mega-menu.
- A single outcome-led hero headline with a one-sentence subhead naming the agent pipeline, a prominent CTA, and free-credit reassurance microcopy directly beneath it.
- **A step-by-step pipeline walkthrough as the page's centrepiece** — website input, analysis, targeting, outreach, reply handling, optimization — rendered with realistic data (contact names, emails, cost-per-lead) rather than marketing abstractions.
- Testimonial cards that each carry a hard number (lead volume, cost per lead) with quotes kept short.
- Transparent unit pricing stated as a per-email figure with an outcome range, no subscription complexity on the page.
- An accordion FAQ covering setup, cost, deliverability, and compliance.
- A multi-column footer organized by product, databases by region, and resources, with company registration details.
- Light and dark modes, neutral palette, one accent, generous whitespace, progressive disclosure down the page.

### What *not* to take

Explee leads with "hot leads in 24 hours." Your PRD explicitly rejects that positioning (§99: not a lead generator, not cold-email software, not a lead database) and names evidence-backed scoring and revenue attribution as the differentiators (§101, §136). **Copy their craft, not their message.** Also write your own copy, layout rhythm, and illustrations — matching the quality bar, not the page.

### Design tokens

- **Theme:** dark-first with a true light mode. Define all colors as CSS custom properties on `:root`, redefine under `@media (prefers-color-scheme: dark)` guarded by `:root:not([data-theme="light"])` and again under `:root[data-theme="dark"]`.
- **Palette:** a neutral gray ramp (12 steps) plus one saturated accent for CTAs and data emphasis. Add semantic tokens for signal strength (hot / warm / cold) and score bands, since the product leans heavily on scored and ranked data.
- **Type:** one geometric or neo-grotesque sans (Inter, Geist, or Satoshi). Hero at `clamp(2.5rem, 6vw, 4.5rem)`, tight tracking, weight 600–700. Body at 16–17px with 1.6 line height.
- **Surfaces:** 1px hairline borders, 12–16px radii, soft layered shadows, restrained gradient washes behind the hero and section transitions. No glassmorphism on text-bearing surfaces — it hurts contrast.
- **Spacing:** an 8px scale; 96–160px of vertical rhythm between marketing sections.

### Marketing page composition (maps to §12)

| Order | Section | Build note |
|---|---|---|
| 1 | Hero | Headline "Turn your website into a customer acquisition engine" (§12), subhead, "Find My Customers" primary CTA, "See How It Works" secondary, reassurance microcopy |
| 2 | Problem | Short, contrasting activity metrics against revenue (§8.1) |
| 3 | **Pipeline walkthrough** | The signature piece. An auto-advancing stepper: website in, ICP, markets, prospects, signals, research, outreach, reply, meeting, revenue. Build each step from **real design-system components with seeded demo data**, not screenshots — it stays truthful, localizable, and does not rot |
| 4 | Prospect intelligence | A live-feeling prospect table using the §117 columns |
| 5 | Buying signals | Signal cards with source, timestamp, and confidence (§33) — show the evidence, that is the product |
| 6 | AI research + "Why contact this company?" | Render the §35 example format verbatim in shape: claim, confidence, evidence list (§119) |
| 7 | Personalized outreach | Before/after message panels |
| 8 | AI sales agent | The three modes as tabs: Manual, Copilot, Autopilot (§41) |
| 9 | CRM and pipeline | Kanban preview |
| 10 | **Revenue attribution** | Give this the most visual weight — it is the §136 third question and the strongest differentiator |
| 11 | Africa-first | Country chips for the ten launch markets, channel-mix per country (§70) |
| 12 | International | The reverse flow: selling into Africa (§6.2) |
| 13 | Integrations | Logo grid |
| 14 | Case studies | Verified metrics only (§88) |
| 15 | Security | Link to the Trust Center |
| 16 | Pricing | Plan cards plus an interactive estimator that doubles as a §17 free tool |
| 17 | FAQ | AEO-structured accordion (§20) |
| 18 | Final CTA | |
| 19 | Footer | Multi-column: Product, Features, Solutions (industry / use case / country), Databases by country, Resources, Company, Legal, plus a locale switcher |

### Motion

Scroll-reveal on section entry, number count-ups on metrics, auto-advancing pipeline steps with manual override, and hover elevation on cards. Every one of these must be disabled under `prefers-reduced-motion` (§112). Keep the hero free of layout-shifting animation to protect CLS (§103).

### App shell (authenticated)

Fixed left sidebar with the §115 group structure exactly as written (Overview; Find Customers; Engage; Sell; Analyze; Integrations; Billing; Settings). Collapsible to icons. Top bar holds the workspace switcher, global search, a command palette (Cmd-K, §114), notifications, and the user menu. Dashboard laid out per §116. Build the §114 component set in `packages/ui` **before** feature work, or the modules will drift apart.

---

## Part D — Suggested sequencing

Assumes a small team. Adjust to your actual headcount.

| Phase | Rough duration | Can run in parallel with |
|---|---|---|
| 0 Validation | 2–3 weeks | Long-lead applications, A1–A8 decisions |
| 1 Foundation | 3–4 weeks | Design-system build, Phase 0 tail |
| 2 Intelligence | 6–8 weeks | Marketing hero + pipeline section |
| 3 Acquisition | 4–6 weeks | Free tools |
| 4 Sales and revenue | 5–7 weeks | — |
| **MVP ships here** | | §135 checklist, §107 E2E |
| 5 African advantage | 4–6 weeks | Phase 6 content |
| 6 Growth | ongoing | everything |
| 7 Scale | ongoing | driven by customer demand |

### First ten working days

1. Answer A1–A8; commit the decisions as `docs/adr/`.
2. File every long-lead application in the list above.
3. `git init`, monorepo scaffold, docker-compose up, CI green on an empty test.
4. Custom User, Organization, Workspace, Membership, roles — plus the tenant-isolation test.
5. Start Phase 0's manual prospecting the same week. It runs alongside the scaffolding and it is what tells you whether any of the rest is worth building.
