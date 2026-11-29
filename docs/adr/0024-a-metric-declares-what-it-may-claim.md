# 24. A metric declares what it may claim

Date: 2026-11-29

## Status

Accepted.

## Context

PRD §47 lists twenty metrics across four groups. §116 fixes the dashboard's
layout, §118 fixes the campaign view's, and §89 gives a ten-step activation
funnel.

Those twenty metrics are not equally knowable. Three of them this product
will never produce; several more are computable but incomplete in ways that
matter. A screen that renders all twenty identically is asserting twenty
equally solid facts, and the reader has no way to tell which four are not
facts at all.

Gate U had already caught the sharpest version of this. The dashboard printed
§89's funnel as a static list of step names — "First campaign / First reply /
First customer" — with nothing behind it. A tester could not tell whether
they had done the step, whether the product could see it, or whether the
feature existed.

## Decision

### Every metric carries its own state, and the type enforces it

`Metric.state` is one of:

- **measured** — counted, and the number is what it says.
- **caveated** — computable but incomplete in a way that matters. `note`
  travels with the value and must be rendered.
- **unavailable** — no source. `value` is `None` and `note` says why.

`Metric.__post_init__` raises if a non-measured metric has no note, and
raises if an unavailable one carries a value. The second is the important
one: *unavailable* and *zero* are opposite claims, and a type that permits
both at once permits the bug.

Unavailable metrics are **in the payload**, not missing from it. Dropping
them would make the screen look complete. The dashboard groups them so a
client can render "what we cannot tell you, and why" as a block, rather than
scattering blanks through a grid of numbers where they read as zeros.

### Three metrics §47 asks for that this product will not produce

**`visitors`** — the owner's decision of 2026-10-10: no tracking snippet, no
event ingestion, no visitor identifiers. The note says *"permanent, not
pending"*, because "coming later" would be untrue and would keep the question
alive every quarter.

**`ltv`** — lifetime value extrapolates what a customer will *become* worth.
This product knows revenue so far, which is a floor: most customers have not
finished. Reporting the floor under the heading LTV would understate it early
and be read as a forecast. It is offered separately as
`revenue_per_customer_so_far`, under its own name.

**`proposals`** — §47 wants a count of deals at proposal stage, and ADR 0021
made stage names the customer's own. Nothing in this product matches a stage
by name, so "which stage means proposal" is a question only they can answer.
The pipeline is reported stage by stage instead, and the metric names the
limitation rather than guessing from a string.

This is the first time a PRD requirement has been declined on the strength of
an earlier ADR. That is the system working: ADR 0021 traded a named metric
for a renameable pipeline, and this is the bill arriving.

### Churn needs a denominator that exists

Churn is leavers over a population that could have left. Three customers all
signed this month is **not** a 0% churn rate — nobody has had the chance. The
denominator is customers who already existed when the window opened, and with
none the metric reports unavailable.

### Show rate, positive replies

`show_rate` is unavailable until somebody has marked a finished meeting, for
ADR 0022's reason: a clock cannot tell a no-show from a two-hour deep dive.

`positive_replies` became computable with 4.1's classifier (`interested`,
`meeting_request`) and is **caveated**, not measured. It is read from a reply
by a model rather than counted like a reply arriving, and the note says how
many replies have not been classified. ADR 0020 keeps labels out of
decisions; this is the one place a label becomes a number, and it says so.

`messages` is caveated too, with §8.8 quoted in its own note, so a client
cannot promote it by accident.

### Order is the contract

Both dashboard payloads are **ordered**, and the order is the hierarchy §118
and §8.8 require:

- `headline` holds outcomes. §116's four, in its order: customers, pipeline,
  revenue, meetings. For a campaign: qualified opportunities, revenue,
  customers, meetings, opportunities.
- `diagnostics` holds audience, messages sent, delivery and replies — the
  numbers you need to debug a campaign that is not working, and must not
  optimise for.

Putting the split in the data rather than in a stylesheet means a client that
renders the fields in sequence gets the hierarchy for free, and a client that
reorders them has decided to. §8.8's reasoning is that *"the largest number
on a screen is what the user optimizes"*, and a campaign view led by "4,210
sent" trains a team to send more mail whatever else is on the page.

### Per-campaign return is refused

Organisation-wide return on platform spend exists, with ADR 0023's caveat.
Per campaign it does not: the platform's AI spend is mostly not
campaign-scoped (research happens before any campaign), and salaries and
advertising are invisible to it entirely. Splitting a number it cannot split
would produce a per-campaign ROI that is an artefact of an allocation nobody
chose.

### The funnel distinguishes three states, and back-fills

`reached`, `not_reached`, `unmeasurable`. The first step — §89's *Visitor* —
is permanently unmeasurable, because showing 0 would read as "nobody has ever
visited your site". It is excluded from the denominator, so "3 of 9" never
counts a step nobody can reach.

`next_step` is the first unreached measurable step, with a sentence and a
link. Steps after it are not failures; they are not due yet, and colouring
them red teaches people to ignore the colour.

Steps are **back-filled** from the furthest one actually reached, and the
back-fill is recorded on the step. Somebody who imported a list never "found"
a prospect through discovery, and a funnel marking that step unreached while
the campaign after it is reached is visibly wrong. The usual fix — hiding the
inconsistency — hides real information, so the step is marked reached *and*
`inferred`, and the screen says "implied by a later step".

### A snapshot is kept because it cannot be reconstructed

Counting today's customers is a query. Counting them as they were last March
is not: deals get edited, opportunities close, companies are deleted. Same
argument as 3.3h's experiment arms and ADR 0021's stage history — the
question arrives later and the data has to already exist.

**A metric with no source writes no row.** A zero in `MetricSnapshot` is a
counted zero, and anything reading the table may treat it as one. The
consequence is gaps in a series, and `series()` leaves them as gaps: a
missing day means the metric could not be measured then, and a chart that
joins the line across it draws a trend nobody observed. The API says so in
the payload.

## Consequences

The dashboard now shows real numbers and a real funnel, which closes the
third of Gate U's four blockers. The remaining two are a per-organisation AI
spend cap and a mailbox connection screen; the fourth, hosting, is not code.

The screen will often say "not measured" — four times on an empty workspace.
That looks less finished than a grid of zeros. It is also the difference
between a product a customer can trust with a revenue figure and one they
cannot, and §8.9 made the choice before this phase existed.

A PRD requirement was declined (`proposals`) on the strength of ADR 0021.
Where that happens again, it belongs here, with the trade named — not
silently satisfied by guessing.
