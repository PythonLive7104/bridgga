# 23. Booked is not received, and unattributed is not zero

Date: 2026-11-29

## Status

Accepted.

## Context

PRD §80 names four entities — Opportunity, Deal, Customer, RevenueEvent —
and §46 gives them one job: answer *which campaigns are generating money?*
It asks for pipeline value, closed revenue, revenue per campaign, CAC and
ROI, through this chain:

```
Campaign → Prospect → Conversation → Meeting → Opportunity → Deal
        → Customer → Revenue
```

A revenue screen is the most consequential thing in this product, because its
numbers get repeated. A founder reads them to an investor; a team decides
where next quarter's effort goes. Every mistake available here is flattering,
which is why they survive review: the total looks healthier, so nobody
queries it.

There are four such mistakes and the product makes none of them.

## Decision

### An estimate is not an agreement

`Opportunity.value_minor` is what somebody hoped to sell.
`Deal.amount_minor` is what was signed. They are routinely different.

**Winning a card does not create a deal.** ADR 0021 kept machines out of
stage decisions; this is the other direction and a different reason: a deal
is a financial record somebody is accountable for, and inventing one from a
drag is how a revenue figure becomes untrustworthy in week one.

`sign()` **requires an amount** and does not default to the estimate. The
estimate is what the screen offers, not what the code assumes. Both are kept
and both are returned, so a team can see how their forecasting is doing.

A won opportunity with no deal is shown as **work owed**, not filled in.

### An agreement is not money received

A signed annual contract worth 12,000 is a commitment that produces revenue
over a year, some of which may never arrive. `Deal.amount_minor` is *booked*;
`RevenueEvent` is *recognised*; **nothing adds them**. They are separate
fields in the report, separate columns on the screen, and money received is
the headline.

`RevenueKind.INVOICED` exists and is deliberately not recognised. An invoice
is a claim on somebody; cash is cash. Products that conflate them report
revenue that later has to be taken back.

### The ledger is append-only and a refund is a negative row

ADR 0005's reasoning about credits, applied to the thing customers argue
about most: a figure that can be overwritten cannot be reconciled. A refund
does not edit the payment — the history still shows money arriving and later
going back.

A check constraint ties the sign to the kind, because the service is not the
only way rows get created and a mistyped sign turns money going out into
revenue. That is the error most likely to survive review.

`reference` is unique per organization, so importing the same statement twice
— a normal accident — does not double the revenue.

### Unattributed revenue is a row, not a silence and not a guess

A deal reaches a campaign only if the chain is unbroken: it has an
opportunity, the opportunity was opened by a reply, and that conversation
came from a campaign. Any break and the money is **unattributed**.

Two things must not happen to it.

It must not be **silently dropped**. A per-campaign table summing to less
than the total, without saying so, claims the campaigns produced all of it.
So `unattributed` is a row with its own total and count, and
`accounts_for_everything` is False whenever it is non-zero — a flag a screen
reads before drawing a pie chart.

It must not be **assigned to the nearest campaign**. "They were in a campaign
once" is not "that campaign produced this sale", and blurring them tells a
customer to spend more on something that did not work.

`chain_for()` names *where* the chain broke, because the two common breaks
need different work: no opportunity means somebody recorded a deal outside
the pipeline, which is a data-entry problem; no campaign means the
conversation started another way, which is not.

### First touch, and it says so

The attributed campaign is the one whose message opened the conversation.
`MODEL` names it in every report so nobody reads a number as multi-touch.
Multi-touch needs a weighting decision that belongs to the customer; inventing
one would make every figure an artefact of a choice nobody made.

### CAC is not computable here, so it is not claimed

§46 asks for CAC and ROI. The only cost this platform observes is its own AI
spend, in `billing.UsageRecord`. Salaries, commission, advertising and
provider fees are invisible to it.

A number built on AI spend alone and labelled CAC would be wrong by roughly
the cost of a salesperson, **in the flattering direction**. So the product
computes `spend_per_customer` and `return_on_platform_spend`, names them
that, and attaches `CostBasis` — whose `complete` is permanently False and
whose `excludes` list travels with every figure derived from it. The screen
prints the caveat directly under the heading, not as a footnote, because
these are the two numbers most likely to be repeated to somebody else.

Ratios are computed **within one currency only**. A ratio of naira revenue to
dollar spend is not a ratio.

`spend_per_customer` is empty with no customers, rather than showing the whole
spend as the cost of acquiring nobody.

### Totals are per currency

Same rule as the pipeline board and for the same reason (ADR 0005). Twelve
currencies ship; a total across them is not a number.

### A churned customer stays

With the date and the reason. Deleting the row would make retention
unmeasurable *while making the numbers look better*, which is the combination
to be most suspicious of. `became_customer_on` never moves, including when
somebody comes back, because "how long have they been with us" is measured
from the first signature.

## Consequences

**The experiment report is complete.** `available_outcomes()` now has a live
source for all four columns — replies (3.8), qualified opportunities (4.2),
booked meetings (4.3) and paying customers (4.4). The machinery that reports
an outcome as unavailable stays and still checks each one: an organization
that has never signed a deal has no source, and a zero would say "nothing
converted" when it means "nothing has happened yet".

**Revenue will usually be under-attributed, and visibly so.** Most teams will
see a large unattributed row, because most deals have a messy history. That
is a worse-looking screen than a competitor's confident pie chart, and it is
the truth. A product that attributed everything would be telling customers
where to spend money based on a guess it never disclosed.

**Deals can exist outside the pipeline.** `Deal.opportunity` is nullable,
because an inbound customer who signed without ever being a card is still
revenue. Refusing them would make the revenue total wrong in order to keep
the chain tidy — the wrong trade, and the reason the unattributed row has to
work properly rather than be an edge case.

The generic tenant-isolation suite needed a small hint table
(`_FIELD_HINTS`), because `model_bakery` fills integer fields with any
integer and cannot see a check constraint. Weakening the constraints so a
generic test could build a row was the alternative, and the constraints are
there because money is involved.
