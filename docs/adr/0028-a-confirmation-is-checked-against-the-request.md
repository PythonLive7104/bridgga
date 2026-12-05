# 28. A payment confirmation is checked against what we asked for

Date: 2026-12-05

## Status

Accepted.

## Context

PRD sections 67-69 ask for subscriptions, upgrades, downgrades, cancellations,
invoices and credits, with African payment rails first. The owner chose Bachs
(docs.bachs.io). The official documentation covers checkout sessions, saved
cards, off-session charges, webhook signing and retries, and idempotency. It
did **not** cover, as far as it could be read: the refund and dispute payloads,
the `collection.failed` payload, or where a customer id sits on a checkout
object. Bachs's own subscription products are USD-card-only and created only by
completing a checkout, so they are not used.

## Decision

### We run the subscription; Bachs takes the money

Bachs is used for one-time checkouts with `save_payment_method`, then charges
the saved card (`POST /v1/charges`) at renewal. The subscription state, dates,
grace and downgrades live here, where they can be tested and where a second
provider can be added without moving them. The cost is that renewal logic is
ours to get right, which is why it is the most tested part.

### A `Payment` row exists before the customer is sent anywhere

It records the amount and currency we expect. A webhook saying "paid" is looked
up against it and compared. A confirmation for a different amount is held as
`mismatch`; one that matches no row is recorded as `unmatched` and grants
nothing. **Access never follows a payload's own claims.** Only
`collection.succeeded`, whose fields are documented, grants anything.

### Events are applied once

`WebhookEvent` has a unique `(provider, event_id)`; a redelivery returns 200 and
changes nothing, because the provider retries anything else. A second, different
event for an already-paid payment also grants nothing more. Signatures are
HMAC-SHA256 over `timestamp.raw_body`, checked on the raw bytes, with a five
minute tolerance, support for several `v1` values during secret rotation, and one
identical refusal for every failure.

### Failure degrades and never deletes

A declined renewal starts seven days of grace with a retry a day, then the
workspace moves to the Free plan. Data is untouched; plan limits apply. Cancelling
keeps access until the paid period ends. A downgrade takes effect at renewal and
refunds nothing. An upgrade is charged now for the difference, prorated over the
time left, with a one dollar floor.

### Where the documentation ran out, the code fails safe

- No customer id found on the checkout: the saved card is not attached, and
  renewal emails a payment link instead of charging. Slower, never silent.
- Refund and dispute events: recorded and flagged for a person. Access is not
  changed automatically on a payload nobody has seen.
- A failed *checkout* is ignored (Bachs leaves it open for another try); only a
  failed *charge to a saved card* fails a payment.

### No provider, no problem

`BACHS_SECRET_KEY` is optional. Without it everything works except paying, and
the page says so. The key's prefix selects sandbox or live; there is no separate
switch to set wrongly.

### Receipts, not tax invoices

A paid `Payment` gets a receipt reference. Tax is not calculated and the screen
says these are not tax invoices for any country. Receipt numbers are unique and
increasing but have gaps. Payment facts (receipt numbers, dates, amounts, billing
name and tax id, never card details) survive a workspace deletion in the
`DeletionReceipt`, because accounting rules generally require it.

## Not built

- **Credit packs.** Nothing consumes credits yet (the AI budget is a dollar cap,
  ADR 0025), so selling them would be selling something with no use. The plan
  allowance is granted to the ledger as designed.
- **Per-seat billing, add-ons, metered usage billing, tax calculation,
  in-product refunds, NGN or other local-currency pricing.** Prices are USD, by
  card. Local currencies are a pricing decision (PRD section 68) and Bachs's
  card corridors for charges are USD and NGN only.
- **Paystack, Flutterwave, Stripe.** The provider boundary
  (`apps.billing.providers`) is where they would go.

## Consequences

**Untested against Bachs.** Everything here was verified against a stand-in built
from documentation. The sandbox walk-through in `docs/deploy.md` is a required
step, and the three things to check are written down there.
