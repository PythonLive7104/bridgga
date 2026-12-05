# 26. A notification is a pointer, and it must never break what raised it

Date: 2026-12-05

## Status

Accepted.

## Context

PRD section 73 lists four channels and eight events. Testers will not sit on
the inbox page: someone has to tell them a prospect replied, a meeting was
booked or a mailbox stopped working. Signup mail also had no real sender until
Resend was added (the same change, `apps.common.resend_backend`).

## Decision

**A notification is a pointer, not a record.** It carries a title, a line of
context and an in-app link. The reply, the meeting and the deal stay the truth
in their own tables, and nothing reads notifications for analytics.

**Addressed to a person, gated by capability.** One row per recipient, so
"read" means that person read it. Recipients are members whose role holds the
capability that makes the event visible to them: a viewer is not emailed about
a failing mailbox and a sales rep cannot fix one.

**Emitters never raise.** `notify` swallows and logs. A reply that is
classified but not announced is a small loss; a classifier that crashes because
mail is down is a large one.

**One event, one notification.** Every emitter passes a `dedupe_key` (the
reply, the meeting, the deal), enforced by a unique constraint per user.
Classification, webhooks and retries all re-run; the bell must not ring twice.
Pause and mailbox errors dedupe per day instead, so a flapping mailbox is one
alert a day, not one per attempt.

**Email defaults follow the cost of waiting.** On by default for hot leads,
bookings, paused campaigns and integration errors. Off for plain replies and
won deals: an email per reply teaches people to filter the sender, after which
the one that mattered is filtered too. Everything is the person's to change.

**Hot lead is a label, not a score.** `interested` and `meeting_request` (ADR
0020) raise HOT_LEAD. Out-of-office, spam and unclear replies raise nothing.

**Email goes out as a Celery task on commit, once.** `emailed_at` is stamped
after a successful send, so a crash retries and a double run sends nothing.
An email-only choice keeps a row to carry the message but hides it from the
bell (`in_app=False`).

**Resend over HTTP**, not its SMTP relay, for the product's own mail: one
request returns an id or a reason. Customers' campaign mail never uses it; it
leaves from each customer's own mailbox.

## Not built, and why

- **Campaign completed.** Completion exists per enrollment
  (`scheduler.py`), not for a campaign. Inventing a whole-campaign finish line
  to have something to announce would be a new product rule.
- **Credits low.** Credits are not consumed anywhere until billing is real
  (Phase 4.8). The AI budget cap (ADR 0025) is the only spend limit, and a
  warning could be added there later.
- **WhatsApp and push.** The PRD says "where appropriate" and "later".

The settings page says the first two are not offered, rather than showing
switches that can never fire.

## Consequences

Six kinds are live. Adding a seventh is one enum value, one capability entry
and one `notify` call. The end-to-end journey asserts a reply, a booking and
a won deal each leave exactly one notification.
