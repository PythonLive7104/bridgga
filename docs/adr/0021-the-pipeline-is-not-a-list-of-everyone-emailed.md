# 21. The pipeline is not a list of everyone emailed

Date: 2026-11-25

## Status

Accepted.

## Context

PRD §44 asks for a CRM: the default nine-stage pipeline — New, Contacted,
Engaged, Qualified, Meeting, Proposal, Negotiation, Won, Lost — plus custom
pipelines, kanban and table views, tasks and ownership.

Two of those nine stage names are the reason this ADR exists. `New` and
`Contacted` describe exactly what a campaign already does to four hundred
people at a time, and the obvious build is to populate the board from the
enrolment list: everybody enrolled becomes a card in New, everybody sent to
moves to Contacted, everybody who replies moves to Engaged. It is one job, it
demos beautifully, and every CRM on the market works that way.

It is also precisely what §8.8 forbids. That rule makes qualified
opportunities and paying customers the only success metrics, bans any proxy
for message volume from standing in for one, and says the rule binds the
product's own screens: *"the largest number on a screen is what the user
optimizes"*. A board auto-populated from enrolments is message volume wearing
a sales word. Four hundred cards in New is a screen that looks like work and
contains none, and a team that starts measuring itself on it will optimise
for sending more mail.

A second problem arrives with custom pipelines. The moment a customer can
rename a stage, every piece of code that asks "is this won?" by comparing a
string is wrong — and they do rename them. "Won" becomes "Signed",
"Qualified" becomes "SQL", "Lost" becomes "Closed — no decision". A pipeline
is the first thing a sales team makes their own.

## Decision

### An opportunity is opened by a fact or a person, never by volume

Two paths, and nothing else:

- **A human reply opens one**, at the last open stage before qualification
  (`Engaged` on the default). That somebody wrote back is a fact, established
  by the same header checks that stop a sequence (ADR 0017). An automatic
  reply opens nothing: an out-of-office is not somebody engaging, and a deal
  opened for one puts a holiday in the forecast.
- **A person opens one by hand.** A referral, a phone call, an inbound
  enquiry, an import.

`New` and `Contacted` therefore look empty for campaign-sourced work, and
that is correct rather than a gap. They are there for the deals that arrive
another way.

**A reply lands short of qualified.** If replying put a deal in a qualifying
stage, the product's headline metric would count anybody who answered an
email — which is the proxy §8.8 bans, one stage further along.

### No model moves a deal

The §42 classifier can read a reply as `meeting_request`. It may not put the
card in Meeting. ADR 0020 settled that a label sorts an inbox and does not
decide; a pipeline stage is a decision with a forecast attached, and a
forecast moved by a model is a forecast nobody owns.

### The meaning lives in the flags, not the name

Nothing in this product matches a stage by name. Two declared properties
carry the meaning:

- `kind` — `open`, `won` or `lost`. Three values, not two, because a report
  that cannot separate won from lost cannot produce a win rate.
- `counts_as_qualified` — whether reaching here makes the deal a qualified
  opportunity, which is §8.8's headline metric.

Both are stored flags rather than derived from position, because a position
is not a meaning: a deal can be dragged from Contacted straight to
Negotiation, and a rule based on "has passed stage 4" would have to decide
about a stage it never touched.

On the default pipeline the qualification line is drawn at `Qualified` and
everything past it counts, because qualification is a door rather than a
room — a deal in Negotiation is qualified whether or not anybody re-ticked a
box, and a count that fell when a deal progressed would be absurd.

A pipeline where nothing is marked as qualifying is a legitimate
configuration. The metric then reports itself as **unavailable, not zero**
(§8.9, ADR 0009).

### Qualified is two questions, and both are kept

`qualified_at` is stamped the first time a deal enters a qualifying stage and
is **never cleared**. The current stage answers a different question.

The split matters because different readers ask. A campaign report
attributing qualified opportunities to an experiment arm is a historical
claim: if dragging a card backwards this morning silently reduced last
quarter's number, no report could be trusted twice. The board, meanwhile,
must show where the deal is today.

### History is written at the time, because it cannot be reconstructed

Every move writes a `StageChange` with who moved it — null for a machine,
which only ever happens on the first entry when a reply opened the deal. The
first entry is recorded like any other, because a history that starts at the
second move cannot say how long a deal sat in the stage it was created in.

Same reasoning as 3.3h's experiment arms: the question gets asked later and
the data has to already exist.

### A stage with work in it cannot be deleted

Deleting means moving its opportunities first, as an explicit act. The
alternative loses deals, and a sales team losing a deal to a configuration
change is the kind of thing that ends a trial. A pipeline must also keep at
least one `won` stage, or there is no way to record a sale. Several `lost`
stages are allowed — "lost to a competitor" and "no budget" are different
lessons, and one Lost column throws the difference away.

### One open deal per person per pipeline

Enforced by a partial unique index. The auto-open path runs on every human
reply, so without it somebody who replies three times gets three cards, and a
board full of duplicates is a board nobody trusts. A second deal is allowed
once the first is closed, which is the real case — last year's customer,
renewing.

Opening a duplicate **returns the existing card** rather than raising. Both
callers want the same thing: the auto-open path on a second reply wants the
existing card, and a person clicking "add to pipeline" on a thread already in
the pipeline wants to be shown it rather than told off.

### A total across currencies is not a number

ADR 0005 keeps money as minor units plus a currency, and the product ships to
markets using twelve of them. 400,000 NGN plus 400 USD is not 400,400 of
anything, so every total is **per currency** and a mixed pipeline shows
several figures rather than one wrong one. Converting would need a rate, a
date, and a decision about which — none of which the product has.

`value_minor` is nullable, and an unsized deal is counted and named
separately rather than treated as a deal worth nothing. A pipeline reported
as worth 2.4m when half the cards have no figure is a forecast built on a
hole.

## Consequences

Three things that had been reporting themselves as unbuilt now work:

- `briefing.crm_stage` returns a real stage. It used to return `None` and
  name the phase that would supply one. "Not in the pipeline" is a state
  somebody can act on, and reads differently from a missing feature.
- `experiments.available_outcomes()["qualified"]` flips to live, and
  campaign arms can finally be compared on qualified opportunities — the
  join §8.10 permitted deferring when 3.3h shipped capture without
  attribution.
- The `Pipeline` and `Opportunities` navigation items lead somewhere.

The cost is that the board will look sparse next to a competitor's. A product
that put every emailed prospect on it would show a fuller screen on day one
and a meaningless number for ever. That is the trade, and it is the same one
§8.8 asks the dashboard and the campaign analytics to make.

Demos and paid conversions remain unavailable in the experiment report, now
naming §45's meeting booking and §46's revenue chain rather than "Phase 4".
