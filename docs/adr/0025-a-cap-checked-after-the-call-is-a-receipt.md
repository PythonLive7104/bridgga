# 25. A cap checked after the call is a receipt

Date: 2026-11-30

## Status

Accepted.

## Context

Gate U listed four things standing between this product and anybody outside
being given a login. Two were code: a per-organization AI spend cap, and a
screen for connecting a mailbox.

The spend cap's case was arithmetic. A signup costs about twelve cents in
onboarding calls alone — three model calls before the person has done
anything — plus a model call per prospect researched. Ten testers browsing
freely is real money, and the failure mode is silent: nobody notices until
the invoice.

The mailbox screen's case was simpler. 3.2 built the whole send path —
encrypted credentials, warmup ramps, sending windows, an SPF/DKIM/DMARC
checker — behind an API with nothing in front of it. A tester could not get
as far as the pre-launch panel without somebody running `curl` for them.

## Decision

### The cap is checked before the call, in one place

`billing.spend.assert_within_cap` sits in `ai.runner.run_prompt`, immediately
after the request is built and immediately before the provider is touched.

**Pre-flight, because a cap checked afterwards is a receipt.** The estimate
uses the provider's own token count through the same path
`estimate_cost_micro_usd` uses, so the number the cap reasons about is the
number the pre-launch panel already showed somebody.

**One place, because every agent must be covered without its author
remembering.** A test asserts the string `assert_within_cap` is still in
`run_prompt`'s source — crude, and it fails loudly on the day somebody
refactors the check out and makes the whole product uncapped.

**An estimate that cannot be produced does not break the call.** A provider
adapter without a working `count_tokens` is a bug in that adapter, and
turning it into "your budget was refused" would send somebody to the billing
page to fix a bug in our code. The estimate falls back to zero, which keeps
the guarantee that matters — a workspace already over its cap is still
stopped, because that test is a fact rather than a forecast — and gives up
only the ability to refuse the particular call that crosses the line. Its
spend is recorded, so the next one is refused.

This was found by an existing test, not by design: `test_ai_layer`'s rogue
provider has no `count_tokens`, and the first version of the check turned
that into an `AttributeError` before the test's own exception could be
raised.

**A refused call writes no `AIJob` row.** Nothing was attempted and nothing
was billed; a jobs table full of calls that never happened would make §59's
cost reporting wrong in the other direction.

### It is a ceiling with a lip, and says so

An estimate can be wrong: a model may return more output tokens than
expected. The guarantee is therefore not "you will never exceed the cap", it
is:

> spend stops within one call of the cap, and that call is the last one.

`MAX_OVERSHOOT_NOTE` ships in the API payload and is printed on the screen.
Claiming an exact ceiling would be false, and the first person to see 10.04
against a cap of 10.00 would stop believing every other number on the page.

### Four states, not one nullable column

`cap_minor_for` resolves in this order:

1. `Subscription.ai_cap_unlimited` — no cap for this workspace, whatever the
   plan says.
2. `Subscription.ai_cap_minor_override` — this number, so support can raise
   one customer without editing a plan everybody else is on.
3. `Plan.ai_monthly_cap_minor` — the plan's quota, null meaning unlimited,
   the idiom the plan's other quotas already use.
4. `DEFAULT_CAP_MINOR` — for a workspace nobody has configured.

The boolean exists because the first draft had three meanings crammed into a
nullable integer, and the test caught it: clearing the override was supposed
to remove the cap and instead fell back to the plan's. Overloading `null` to
mean both "defer to the plan" and "no cap" is how a workspace ends up
uncapped because somebody meant to reset it.

**A cap of zero is refused** by the API rather than interpreted. Zero would
stop every AI feature, and somebody typing it almost certainly meant
unlimited. The endpoint says so rather than guessing.

### Capped by default

A new workspace with no subscription gets `DEFAULT_CAP_MINOR` — five dollars,
about forty onboardings. A person evaluating the product will not meet it; a
runaway script will, which is the point. Unlimited-by-default is how a free
trial becomes a surprise bill.

### The period is a month somebody recognises

The subscription's billing period where one is set, so the budget resets when
the customer is charged. The calendar month otherwise. Not a rolling thirty
days: somebody asking "how much have we spent this month" means the month.

### Hitting the cap is a 402, not a 500

The request was understood and refused for a reason the caller can act on.
The message names what is spent, what the cap is, when it resets and who can
raise it — because whoever sees it is in the middle of something.

## The mailbox screen

Nothing new behind it; the API was complete. Three things the screen does
that a thinner one would not:

**It separates "saved" from "connected".** 3.2's rule is that a mailbox is
connected only when something proved it. The form leaves it `pending` and a
separate Verify does the proving, and the screen says so rather than showing
a green tick on a row that has never sent anything.

**It reports three domain states, not two.** `unknown` means the DNS lookup
did not answer, which is not `fail`. Telling somebody their SPF is broken
when the query timed out sends them to rewrite a record that was fine.

**It names the two providers that cannot be connected.** Gmail and Microsoft
need an OAuth app registration that needs a verified application at a public
domain — the same wall ADR 0022 hit for calendars. A gap in a provider list
is a question; the card is an answer, and it points at the SMTP route that
works today.

## Consequences

Gate U's two code blockers are closed. What remains is hosting with a real
domain and TLS, which needs an account and a card, and which also unblocks
the two OAuth integrations and the Phase 3 exit gate's publicly reachable
webhook.

The cap will occasionally refuse work somebody wanted done. That is the
feature: the alternative is an invoice nobody saw coming, and a product that
let a trial run up a bill would not get a second one.

Writing the cap's own frontend surfaced a type that guessed the domain
report's shape — `checks` with `expected`, where the API returns `findings`
with `fix`. Typecheck passed either way, because the field was typed loose.
It is now typed to the real shape.
