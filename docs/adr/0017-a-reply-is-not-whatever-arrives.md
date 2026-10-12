# ADR 0017 — A reply is not whatever arrives

**Status:** Accepted
**Date:** 2026-10-12
**Phase:** 3.8
**PRD:** §42 (reply detection), §43 (unified inbox), §63 (opt-out), §8.9 (claims, not facts)

## Context

§42 asks the product to detect replies. Three things make that harder than it
sounds, and each one has a wrong answer that looks right in testing.

**Everything that arrives looks like a reply.** An out-of-office, a bounce
delivered as email rather than through a webhook, a mailing-list digest and a
genuine answer all land in the same folder with the same shape.

**Every reply contains our own message.** Clients quote what they are
answering, so an inbound reply contains our footer, which says *"To stop
receiving these"*.

**Threading is sometimes a guess.** A reply with proper headers can be matched
exactly. One forwarded through a colleague, or sent from a phone client that
drops `In-Reply-To`, cannot.

## Decisions

### 1. We choose the Message-ID, at plan time

`Message.rfc_message_id` is set when a message is planned, as
`<{public_id}@{domain}>`, and handed to the provider as a header.

The alternative is to use the id the provider returns. That leaves a gap: a
worker that dies between the send succeeding and the id being saved has put a
message in somebody's inbox that we can never recognise the answer to.
Deciding beforehand closes it, and because the id embeds the row's own
`public_id` an inbound `In-Reply-To` resolves to exactly one message with no
heuristics.

This exposed a latent bug. `message[key] = value` on a Python `EmailMessage`
*appends*, so supplying a `Message-ID` through the existing header loop
produced **two** of them — malformed, and rejected outright by some receiving
servers. The loop now deletes before setting.

### 2. The opt-out check reads the new text, and only its opening

`InboundMessage.new_text` is the body with quoted history and signature
removed. Everything downstream reads it: the opt-out check, the inbox
preview, and the classification agent in 4.1.

Without this, a keyword check for "unsubscribe" matches **every reply we ever
receive**, because every reply quotes our footer. Somebody writing "sure,
happy to talk" would be suppressed for it.

Quote-stripping is best-effort and will sometimes fail on a client nobody has
seen, so the opt-out check runs on the **first paragraph** of the new text
rather than all of it. Somebody asking to be removed does so at the start, not
after three paragraphs of our own quoted text. Two layers, because the cost of
a false opt-out is a prospect lost silently and the cost of a missed one is a
compliance failure — both too expensive for one imperfect regex.

The phrase list is deliberately narrow. One xfailing test records the case
that cannot be solved this way: *"How does your unsubscribe handling work for
our own campaigns?"* is indistinguishable from a request by keyword, and §42's
classification agent is where that gets resolved.

### 3. An auto-reply is stored and is not a reply

`is_human` is the field everything else keys on. A machine message never stops
a sequence and never puts a thread in "needs a response".

Treated as a reply, an out-of-office stops a sequence for somebody's holiday
and fills the inbox with work that does not exist. Discarded, it loses "back
on the 14th", which is worth knowing and worth following up after.

Detection checks **headers first** — RFC 3834's `Auto-Submitted` exists
exactly for this — and the subject and sender only as fallbacks. A human can
genuinely write "I am out of the office next week" in a real reply; a header
cannot be written by accident.

### 4. Only a certain match stops a sequence

Four strategies, recorded on the row in descending certainty: `In-Reply-To`,
`References`, subject-and-sender, sender-only.

The first two prove the link. The last two infer it, and are good enough to
show a reply beside a thread but **not** good enough to cancel follow-ups
somebody approved. A wrong stop means a prospect who never answered drops
quietly out of a campaign, and nobody notices — whereas a missed stop means
one extra follow-up to somebody who did answer, which is visible and
recoverable.

Recording the strategy is §8.9 applied to threading: "this reply belongs to
that campaign" is a claim, and a mis-threaded reply is far easier to explain
when the product can say why it made the link.

### 5. A conversation belongs to a person, not a campaign

Unique on `(organization, person, mailbox)`. Somebody emailed by two campaigns
who answers once has had **one** conversation with the business; showing it
twice, or attributing the answer to whichever campaign matched first, would
misrepresent what happened. The campaign that started it is recorded and the
thread outlives it.

### 6. Reading is bounded, read-only, and its own cursor

`fetch_imap` opens the folder **read-only**. The mailbox belongs to the
customer and may be the one they read by hand; a sync that marked messages
read would hide a real conversation from the person having it.

`last_seen()` derives the cursor from the newest stored reply rather than from
a stored pointer, with a day of overlap because IMAP's `SINCE` has
day granularity. The data is the cursor, so a lost or stale pointer cannot
cause a gap.

A first sync looks back 30 days and takes at most 100 messages per run,
newest first. An unbounded first sync on a mailbox with ten years of history
would pull everything, thread almost none of it, and block the pass for an
hour.

### 7. Gmail and Graph refuse with a way forward

Both need an OAuth app registration this deployment does not have. They raise
`NotConfigured` naming IMAP, which works today with an app password — the same
pattern as sending in 3.2, for the same reason: a provider that silently does
nothing is worse than one that plainly says it is not ready.

## Consequences

- The inbound webhook reuses 3.7's verification wholesale, and needs it more:
  a forged reply could stop a campaign, open a thread that never happened, or
  — since the body is checked for an opt-out — suppress an address.
- Conversations use page-number pagination, not cursors. `CursorPagination`
  imposes `-created_at`, which would sort an inbox by when each thread was
  *opened* rather than by who replied most recently. Same correctness issue as
  the ranked prospect list in 2.9.
- `stop_on_reply` has promised this behaviour since 3.3 and had nothing to
  trigger it. It does now.
- An auto-reply that also contains an opt-out is both things at once: it does
  not count as a reply, and the request is still honoured.

## Verified

Against the workspace, with a reply quoting our real footer back at us:
threaded `in_reply_to` with certainty, read as an opt-out **False**, new text
reduced to the one sentence the person wrote, enrolment moved to `replied`,
and the queued follow-up cancelled. An out-of-office from a second prospect
stored as a machine message with the enrolment left `active`. A third asking
to be removed suppressed with reason `unsubscribed`, after which the 3.1 guard
refused to send to them. The first reply delivered again stored nothing and
left the conversation's reply count at one.
