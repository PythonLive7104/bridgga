# ADR 0018 — A copy button, not a send button

**Status:** Accepted
**Date:** 2026-10-12
**Phase:** 3.9
**PRD:** §43 (unified inbox), §8.4 (human control), §8.9 (claims, not facts), §41 (AI agent, Phase 7)

## Context

§43 asks for nine things on a conversation, and one of them is a
**"recommended response"**. The others are a summary, a next action, and six
facts the product already holds.

The recommended response is a draft reply to a real person who is now in a
conversation with this business. It is the second most dangerous output in the
product, after the cold message itself — and more dangerous in one specific
way: a cold message goes to a stranger who owes nothing, while this goes to
somebody who has engaged and is waiting for an answer.

Asked to answer *"how much does it cost, and can you start next week?"* a
model answers both. It produces a figure and offers a date. Both are fluent,
neither was authorised, and the salesperson's name is on it.

## Decisions

### 1. There is no send endpoint, and the screen says so with its button

The inbox renders the draft with a **Copy** button. Not a Send button, and not
a disabled one — there is no send path behind this screen at all, and a test
asserts that `send`, `reply`, `send-draft` and `send_reply` all return 404.

§8.4 keeps a human in the loop. §41 puts autonomous replying behind an
approved knowledge base, a communication policy, prohibited topics, escalation
rules and an audit log — Phase 7, deliberately, and gated on all of those.

A Send button here would be a promise the backend cannot keep, and the kind of
affordance that gets wired up later "just to finish the feature".

### 2. The draft is rejected whole if it promises anything

`verify_draft` refuses on: a figure not already in the thread or the seller's
own description, a specific date or time, a claim that something is attached
or already sent, a discount, a guarantee, or any of the template tells shared
with 3.4.

Rejected rather than edited, for the same reason as 3.4: a reply with its
promise deleted is a reply nobody wrote, and the gap sits exactly where the
recipient's question was. The thread is then shown with a summary and no
draft, which is a small inconvenience next to a customer retracting a price
they do not charge.

**`commitments_avoided` is shown next to the draft.** A draft that withholds a
price is only trustworthy if the salesperson can see the price was withheld on
purpose and is therefore still open. Hiding that would make a careful draft
look like an incomplete one.

### 3. `next_action` and `draft_reply` must agree

A draft attached to `needs_a_human` or `close` is refused. Otherwise the
product says "read this one yourself" beside text somebody can copy, and the
text wins.

`needs_a_human` is in the enum precisely so a cautious model has an honest
answer available. A closed vocabulary rather than free text, for the same
reason as `SignalType`: "follow up appropriately" cannot be sorted, filtered
or counted, and an inbox whose next action is a sentence is an inbox of
sentences.

### 4. The brief is written on request and cached against the reply count

A paid model call per page view would bill a customer for scrolling an inbox.
So the `thread` endpoint is a GET that returns whatever was already written,
and `brief` is a POST.

The cache key is `ai_brief_inbound_count`, not a timestamp. A brief goes stale
when something new arrives, not when a clock runs out — and the screen says so
when it has.

Measured at **$0.0016 per brief** on `gpt-5-mini`, and a viewer cannot trigger
one: writing a brief needs `CONVERSATION_REPLY`.

### 5. The CRM stage is reported as missing, not derived

§43 lists a CRM stage. §44's nine-stage pipeline does not exist until Phase
4.2.

`LeadStatus` has seven values and they are not those nine. Mapping one onto
the other would produce a plausible-looking stage that disagrees with the
pipeline the moment one exists — §8.9's "unmeasured is not measured" applied
to a label rather than a number. So `crm_stage()` returns `stage: None` with
`stage_source` naming the phase, and returns the lead's own status beside it,
labelled as what it is.

Same pattern as 3.3h's `OUTCOME_SOURCES`: when a phase lands, one thing
changes and nothing else has to.

### 6. The thread is derived, not denormalised

Outbound messages belong to an enrolment and a campaign. A `conversation`
foreign key on them would have to be backfilled when a thread opens —
conversations are created on the first *reply*, after the sending happened —
and a backfill is a thing that can be half done. Two queries and a merge is
always right.

The thread shows `new_text` for inbound entries, not `body`. A view built from
the body would repeat every earlier entry inside the latest one, because every
reply quotes what it answers.

## A gap this closed

A reply moved the enrolment to `replied` and the conversation to
`needs_response`, and left `Lead.status` at `enrolled`. So the inbox said
somebody had answered and the prospect list said they had not — two screens
disagreeing about the same fact, which is how a customer stops trusting
either.

`_mark_engaged` now moves the lead, and **only forward**: a lead a human
qualified or disqualified is not reset by an email arriving. An automatic
reply does not move it at all, which is the 3.8 distinction carried one
layer further.

## Verified

Against the workspace with a real model call, on a reply that asked for a
price *and* a start date — the two things that cannot be promised — with our
own unsubscribe footer quoted back in it.

The footer was stripped. The model refused both commitments and named both in
`commitments_avoided`. It listed six things it did not know, set confidence
`low` for a two-line thread, and asked for the volume and timezone instead.
A second request for the brief returned the stored one and spent nothing.
