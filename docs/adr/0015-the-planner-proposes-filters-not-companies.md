# ADR 0015 — The planner proposes filters, not companies

**Status:** Accepted
**Date:** 2026-10-11
**Phase:** 3.6
**PRD:** §37 (AI Campaign Planner), §8.9 (AI scores are claims, never facts)

## Context

§37 gives the planner a one-sentence brief and asks it to generate ten things,
two of which are **"target companies"** and **"decision makers"**.

A language model does this easily. Asked for Nigerian fintechs it will produce
eight names and a plausible contact at each, in one second, with no hedging.
The output is indistinguishable in form from research.

It is not research. Those names come from training data: some companies have
been acquired, some renamed, some never existed, and crucially **none of them
is in the customer's workspace**. There is no record to open, no provenance,
no contact detail that was ever verified. A customer reading a confident list
of eight target companies would reasonably email them.

This is the same failure §8.9 was written about, in its most expensive form:
the claim is not shown to the customer to judge, it is shown to them as a work
product to act on.

## Decision

**The planner cannot express a company or a person. It expresses filters.**

`PlanTargeting` has countries, industries, employee ranges, technologies, job
*titles* and signal types — the exact filter set `apps.companies.search`
already takes. There is no field a company name could go in.

The audience on the plan is then a `COUNT` against the customer's own records,
run through the existing prospect search. It is the one number on the plan that
is a fact rather than a proposal.

Three supporting decisions follow:

**`verify()` enforces it in code.** The prompt also forbids naming companies,
but a prompt is a request. Anything resembling an email address or a web
domain in the plan's prose rejects the whole plan, with the reason shown. A
plan saying "start with paystack.com" is refused rather than cleaned up,
because a plan with a sentence deleted is a plan nobody wrote.

**An audience of zero is a finding, not a failure.** The estimate runs the
query twice — once as specified, once without the timing signals — so the
plan can distinguish "nothing in your workspace matches this" from "things
match, but none has the trigger this plan waits for". Those have different
fixes: discovery or an import for the first, patience or a wider filter for
the second. Either is more useful than a list of strangers.

**`assumptions` is a required-in-spirit field.** A one-clause brief does not
state company size, which role buys, what the offer is, or why now. The model
decides all four. §8.9 requires that those decisions be visible, so the prompt
demands them explicitly and the live test fails if the list is short.

## Why not just ask for companies and label them as suggestions

Tried in reasoning and rejected. A label does not survive the journey from
screen to spreadsheet to campaign. "Suggested targets — verify before use" is
read as "targets", and the verification step is the one that gets skipped
under time pressure. The only reliable way to prevent a fabricated prospect
being contacted is for the fabricated prospect never to exist.

## Consequences

- The planner is useful in proportion to how full the workspace is. A customer
  with an empty database gets a plan and an honest zero. That is the correct
  behaviour and it makes the dependency on discovery explicit rather than
  hiding it behind invented names.
- `accept()` creates a **draft** campaign: no mailbox, nobody enrolled,
  nothing scheduled. §37's last line is "user must approve before launch", and
  3.5's pre-launch panel still stands between that draft and a message.
- `accept()` takes a plan body rather than the job id that produced it, so a
  human can edit the strategy and the copy first. The texts that end up on the
  campaign should be ones a person approved; an uneditable plan would make the
  model the author of what gets sent. The body is re-validated against the
  same schema on the way in.
- Advanced tier, unlike every other per-prospect agent. This runs a handful of
  times per customer and what it produces is read, edited and sent to several
  hundred people. Measured at **$0.033 per plan** on `gpt-5.2`.
- Invalid filter values are dropped on the way into the query as well as
  rejected by `verify()`. An employee range the database never stores would
  match nothing, and an audience of zero for that reason looks identical to an
  empty database.

## What the live model actually did

Worth recording, because the behaviour was better than the decision required.

Given a brief that said "AI chat agent" while TryNoBot's stored profile
describes bot and fraud detection, the model did not quietly reconcile them.
It planned the campaign around the real product and said so in `assumptions`:

> The campaign brief mentions selling "an AI chat agent," but no AI chat agent
> product is described in the seller's product list; this plan therefore
> positions TryNoBot rather than a chat agent.

The objections it wrote were honest in the way the prompt asked for and models
usually resist — "That may be a perfectly good reason not to switch", "Then
the best fit may be limited", "if there's no measurable wasted spend, it's
rational to pause". And it named no companies, with no prompting beyond the
standing instruction.
