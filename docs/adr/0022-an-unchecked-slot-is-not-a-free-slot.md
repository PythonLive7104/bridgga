# 22. An unchecked slot is not a free slot

Date: 2026-11-28

## Status

Accepted.

## Context

PRD §45 asks for four calendar integrations — Google Calendar, Microsoft
Calendar, Calendly, Cal.com — and five capabilities: meeting links,
availability, booking, reminders, meeting status and opportunity association.

The cardinal failure of a booking tool is double-booking the person it works
for. They look incompetent, in front of a stranger, because of software. Every
decision below is downstream of avoiding that, and of being honest when it
cannot be avoided.

Two facts make it unavoidable some of the time. First, most teams who would
try this product have not connected a calendar yet, and a booking link that
refuses to work until they do is a booking link nobody uses. Second, two of
the four integrations cannot be built here at all: Google and Microsoft need
an OAuth app registration issued to a verified application at a public domain,
and nothing is deployed. That is the same wall 3.2 hit for Gmail and Microsoft
mailboxes.

## Decision

### Three tiers of certainty, never conflated

| What was consulted | Certainty |
|---|---|
| A meeting we booked — we hold the row | certain |
| A busy block from a calendar synced within 12 hours | checked |
| No calendar, a stale one, or a paused one | **unknown** |

`Availability.checked` carries which applied, and every surface renders a
different sentence for it. With no calendar, the product still offers the
organizer's **declared** working hours — that is useful — and says, on the
public booking page and in the app, that nothing was checked and a time may
already be taken.

Collapsing the three into one list of "free" slots would be asserting the
third as if it were the first, and the person who discovers the difference is
the guest, by being double-booked.

`STALE_AFTER` is twelve hours: a working day. "We looked last Tuesday" is not
"they are free", and a meeting accepted in Outlook this morning against a
calendar synced last night is the exact collision this guards.

### The check runs twice, and the second one is the real one

A slot list is stale the moment it is rendered. Two people can be looking at
the same page; the organizer can accept something in Outlook while a stranger
decides.

So `availability.available()` is for display and `availability.can_book()` is
the gate, sharing their conflict logic by construction so they cannot drift.
The gate runs again **inside the booking transaction with the conflicting rows
locked**, which makes two simultaneous bookings for the same slot impossible
rather than unlikely.

Conflicts are scoped to the **organizer**, not the booking link. Somebody with
three links has one diary, and two links offering the same eleven o'clock is
the most obvious way to double-book them.

### What was checked is recorded on the meeting

`Meeting.calendar_was_checked` is stamped at booking time, because it cannot
be reconstructed: the connection may be fresh now and was not then. It is what
lets a double-booking be explained rather than merely apologised for.

### Slots are walked in the organizer's own zone

Day by day in their timezone, not by adding fixed intervals to a UTC instant.
A daylight-saving change moves 09:00 local by an hour, and a link that
silently started offering 08:00 in November would be a bug nobody could
reproduce in July.

### An outcome is never inferred from the clock

When the end time passes, the status does **not** become `held`. Nobody knows
whether it happened — a no-show and a two-hour deep dive look identical to a
timestamp. It becomes `awaiting_outcome`, and a person says which.

`awaiting_outcome` is the only status a machine writes, and it is deliberately
the one that asserts nothing. It exists so a finished meeting lands in
somebody's queue rather than sitting in `scheduled` looking like it is still
coming.

This is §8.9 applied to the number a sales manager asks for first. A CRM that
marks meetings completed by clock has a show rate that is fiction, and show
rate is what tells a team whether their qualification is working. The
`/meetings` screen reports it as **not measured** until something has been
answered, rather than as 100%.

### A reminder goes through the one door

There is one send path in this product and the compliance guard sits behind it
(3.1, 3.2). A meeting reminder is email to a human and is no exception: it
goes through `send_message` and `assert_sendable` like a campaign message.

A guest who unsubscribed and then booked therefore **does not get the
reminder**, and the row records the block with its reason. That is arguably
over-cautious — they asked for the meeting. It is also the only version with
no path by which a bug emails a suppressed address, and the organizer is shown
the block so they can send a note from their own mailbox. The one door stays
one door.

Reminders are rows, one per offset, with a unique constraint. The sender runs
every few minutes and the only reliable way not to send twice is a row it can
claim. A reminder whose moment has already passed is **not created**: sending
"your meeting is tomorrow" an hour before it starts reads as a system that
does not know what day it is.

### A meeting links an opportunity; it does not move one

§45's "opportunity association" is exactly that. The meeting attaches to the
open deal with that person. It does not advance a stage.

ADR 0020 kept a reply label out of decisions and ADR 0021 kept everything else
out. A booking is a stronger signal than a label and it is still not a
salesperson's judgement about where a deal is. What it does is make the deal
visible, and the person looking at the board moves it.

### Two of the four integrations say what is missing

`providers.CAPABILITIES` is a declared table the UI reads, not something
discovered by calling a vendor:

| Provider | Authenticates with | State |
|---|---|---|
| Calendly | personal access token + webhook | works |
| Cal.com | API key + webhook | works |
| Google | OAuth app registration | **absent** |
| Microsoft | OAuth app registration | **absent** |

A connect button that redirects to a Google error page is worse than an honest
absence: the person clicking it concludes the product is broken rather than
unfinished. Creating a Google connection is refused with the reason, because a
row that can never reach `connected` would sit in the list looking like a
setup somebody half finished.

`UnavailableProvider.busy()` **raises** rather than returning an empty list.
An empty list of busy times means "they are free", which is the one claim this
module must never make by accident.

### Busy blocks hold times, never titles

`BusyBlock` stores a start and an end. The product needs to know *that*
somebody is busy; it has no business holding the content of their private
diary, and a breach of that table should expose nothing but a shape.

## Consequences

The third thing the experiment report was waiting on is now live:
`available_outcomes()["demo"]` counts **meetings booked**, named precisely,
because that is the fact the platform observed. A cancelled meeting does not
count — it was unbooked — while one awaiting its outcome does, since nobody
has said it did not happen. Held and no-show are tracked separately and
reported where they are known. Only `paid` remains unavailable, now naming
§46's revenue chain.

Teams without a connected calendar get a working booking link and a caveat on
every page that shows times. That caveat is a worse demo than a competitor's
confident grid. It is also the truth, and the alternative is a product that
double-books people and cannot say why.
