# ADR 0013 — Two clocks, and the mailbox wins

**Status:** Accepted
**Date:** 2026-10-10
**Phase:** 3.3e
**PRD:** §36 (recipient-timezone awareness), §39 (sending limits)

## Context

PRD §36 asks the scheduler to be recipient-timezone aware. PRD §39 gives every
mailbox its own sending window, expressed in its own timezone.

These two requirements conflict, and the PRD does not say which wins.

A mailbox sending 08:00–18:00 Africa/Lagos has no overlap with a recipient's
working day in Pacific/Auckland: 08:00–18:00 in Lagos is 20:00–06:00 there.
Every message to that recipient must either land outside their working day, or
be sent outside the mailbox's window. There is no third option, and the case
is not exotic — any sender with customers more than about eight hours away
hits it.

Three candidate rules:

1. **Recipient wins.** Widen the mailbox window when a recipient needs it.
2. **Mailbox wins.** Send inside the window; accept a bad local arrival time.
3. **Refuse.** Do not send to recipients whose hours cannot be met.

## Decision

**The mailbox window is a hard constraint. The recipient's local business
hours are a preference.** When both can be satisfied, the message waits for a
moment that satisfies both. When they cannot, the message is sent inside the
mailbox window and `Message.window_note` records that the recipient's local
hours were given up, and what time it will actually arrive for them.

The recipient's hours are 09:00–17:00 on weekdays, deliberately narrower than
a typical mailbox window: it represents "a person is likely at their desk",
not "we are willing to send".

## Why

**The two constraints protect different things, and one of them is
recoverable.**

The recipient's local hours affect how a single message reads. Arriving at
03:00 makes one email look automated. That is a real cost, and it is paid once
per message.

The mailbox window protects the domain's ability to deliver at all. Sending
at hours a human never would is one of the signals mailbox providers use to
classify bulk senders, and the consequence is not per-message — it is the
domain. Lost sending reputation takes weeks to rebuild and sometimes does not
come back.

So rule 1 trades a durable asset for a marginal open rate. Worse, it does so
**silently**: the sender set 08:00–18:00 for a reason, and widening it on
their behalf because a prospect lives elsewhere is a decision they did not
make and would not be told about.

Rule 3 is defensible but wrong for this product. The PRD's secondary market is
explicitly cross-border — §6.2's example is a UK company selling into Nigeria,
and §71 is about African market intelligence for international sellers.
Refusing to contact distant recipients would silently drop exactly the
audience the product exists to reach, and "we did not email them" is a worse
outcome than "we emailed them at 7pm their time".

Rule 2 keeps the sender's decision intact, keeps the message deliverable, and
costs only a sub-optimal arrival time — which is the cheapest of the three
losses and the only one that is visible.

## Consequences

- `next_send_time()` searches forward hour by hour for up to 14 days
  (`HORIZON_HOURS`) for a moment that suits both clocks. Two weeks is long
  enough that if no such moment exists, none exists at all.
- When it gives up, it returns the first moment inside the mailbox window and
  a note. **The note is not optional** — a test asserts it is populated,
  because a scheduling decision a customer cannot explain is one they will
  assume is a bug.
- The recipient's timezone is read from `CountryProfile.timezones`, which the
  market work already seeds and maintains. A second hardcoded country table in
  the scheduler would be a second source of truth and would drift.
- When a recipient's country is unknown, the fallback is the **mailbox's**
  timezone, not UTC. A sender's own timezone is a better guess about their
  prospects than UTC is, and the note says the guess was made.
- If the mailbox window itself is unreachable (no sending days configured,
  typically), the scheduler does not invent a time. It returns the requested
  moment with a note, and `check_mailbox` refuses it at send time with its own
  message. Two components disagreeing politely is better than one of them
  guessing.

## Alternatives rejected

**Store a per-recipient preferred window.** More precise, and unknowable: we
have a country at best, and usually not even that. A field that is empty for
95% of prospects adds a branch without adding information.

**Shift the mailbox window per campaign.** This is rule 1 with extra steps. It
still ends with the domain sending at 03:00, and now the setting that caused
it is two screens away from the mailbox it damaged.

**Send immediately and ignore both clocks.** Simplest, and it is what makes
outbound tools recognisable from the inside of an inbox.

---

## Addendum — the limit that protects the recipient

Added the same day, after verification against real data found what the test
suite could not.

Two campaigns were running in the TryNoBot workspace, each with a sensible
audience. Two prospects matched both. The scheduler handed those two addresses
to the provider **twice each**, and every test passed, because nothing was
duplicated *within* either campaign — which is the only thing
`unique(campaign, person)` can see.

Every other limit in the scheduler protects the sender: the mailbox's daily
allowance, the warmup ramp, the hourly ceiling, the campaign cap. All of them
would happily allow three messages to one person on a Tuesday morning, because
three messages is not a volume problem. The recipient has no limit at all, and
they are the only party who did not agree to any of this.

So `person_verdict()` enforces a minimum gap — `MIN_HOURS_BETWEEN_MESSAGES`,
default 48 — between two messages to the same person from the same
organization, across every campaign. Checked at send time rather than at plan
time, because it depends on what every *other* campaign has done since this
message was written.

Two days was chosen because it is longer than "the same morning" and shorter
than a typical sequence delay: the fixture's three-day follow-up is unaffected,
and a test asserts that, so if the default is ever lowered past the point where
it breaks normal sequences, the suite says so.

One subtlety worth recording: the lookup uses `attempted_at__lte`, not `__lt`.
Every message in a single scheduler pass shares one `now`, so a strict
comparison cannot see the message sent moments earlier in the same pass — which
is precisely the case the check exists for. The message being decided has no
`attempted_at` yet, so it cannot match itself.
