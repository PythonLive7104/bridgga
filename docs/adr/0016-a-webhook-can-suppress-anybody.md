# ADR 0016 — A webhook can suppress anybody, so the signature is the product

**Status:** Accepted
**Date:** 2026-10-12
**Phase:** 3.7
**PRD:** §39 (reputation monitoring), §63 (opt-out), §64 (abuse thresholds), §108 (security testing)

## Context

Providers report delivery outcomes by posting to a URL. Those reports have
consequences: a complaint suppresses an address permanently, a hard bounce
does too, and both move the figures `reputation_warning` compares against a
0.3% threshold.

Which means **the webhook endpoint is a way to remove any email address from a
customer's reachable audience**, silently, from a public URL, with no session
and no login. `COMPLAINED` is in `PERMANENT_REASONS`, so the removal cannot be
undone by re-importing a list. A competitor who learned one URL could quietly
delete a sales pipeline.

§108 names webhook spoofing as a required security test. This ADR records that
signature verification is not hardening around the feature — it *is* the
feature's correctness condition.

## Decisions

### 1. The webhook URL is per mailbox, not per provider

`MailboxConnection.webhook_token` is 24 random bytes in the path.

A single `/webhooks/resend` endpoint was the obvious design and is wrong three
ways. It would receive every customer's events and have to infer the tenant
from the payload — so an event for a message we never recorded could not be
attributed at all. It would need one signing secret shared across tenants. And
it would make the blast radius of a leaked secret the whole platform.

With a token in the path, the organization is known before the body is parsed
and the secret is one customer's alone.

The token is an **identifier, not a credential**. It appears in a URL a third
party stores and it is not what authenticates a request.

### 2. No secret means no processing. There is no grace period.

A mailbox with no stored webhook secret refuses every event.

The tempting alternative is to accept unsigned events until the customer gets
round to configuring signing, so the feature "works out of the box". That is a
window in which anyone who guesses a URL can suppress addresses, and windows
like that stay open for years.

### 3. Verify the raw body, before parsing it

The signature is checked against `request.body` and the payload is parsed only
afterwards. Parsing first means an unauthenticated caller reaches a JSON
parser, and it means the bytes that were verified are not quite the object
that gets acted on.

`hmac.compare_digest` everywhere. A timing-leaky comparison on a public
endpoint is a signature oracle.

### 4. Reject replays on a five-minute window

A signature stays valid forever, so a captured request could be resent to
re-apply its effect. A timestamp outside `REPLAY_WINDOW` is refused, and the
idempotency constraint catches anything that gets through.

### 5. Every refusal is identical

One status, one body, for an unknown token, the wrong provider for a token, a
missing secret, a bad signature, a stale timestamp and an unparseable payload.
The reason is logged, never returned.

A caller that could tell "no such mailbox" from "bad signature" has an oracle
for which tokens exist. Verified in a test that asserts the two responses are
byte-identical.

### 6. SES refuses rather than half-verifying

Amazon delivers through SNS, which signs with an RSA certificate fetched from
a URL **inside the payload**. Implementing that means making an outbound
request to an address an attacker partly controls — the SSRF surface §109
exists to close — and then deciding whether the certificate really belongs to
Amazon. Done carelessly it is worse than no verification, because it looks
like verification.

So `verify_ses` raises `NotConfigured` with an explanation, the same way Gmail
does in 3.2. Postmark's weaker scheme (HTTP basic auth, which authenticates
the request but does not protect its integrity) is implemented and the
limitation is stated in the code rather than implied to be equivalent.

## Idempotency, which is the other half

Every provider retries anything that is not a 2xx, and several deliver the
same event twice in normal operation. Two different failures need covering:

- **The provider sends again.** A unique constraint on
  `(provider, provider_event_id)` makes the second insert collide. Where a
  provider sends no event id — Postmark's deliveries, some SNS notifications —
  `fingerprint()` derives one from the event's content, so a retry is still
  recognised.
- **We crash after storing and before acting.** `applied_at` is stamped when
  an event's consequences are done, and `apply_effects` returns immediately if
  it is already set.

A duplicate returns **200**. Answering an already-seen event with an error
would guarantee the provider sends it again forever.

## Hard, soft, and who pays for a mistake

A hard bounce suppresses; a soft bounce suppresses nobody. An unclear bounce
is treated as **soft**, deliberately: a wrongly-soft bounce costs one retry,
and a wrongly-hard one costs a real buyer who can never be contacted again.
A reputation block is recorded and counted but suppresses nobody, because the
receiving server refused *us*, not the address.

## Counters are counted, not incremented

`bounced_total` is a `COUNT` over stored events, recomputed on each ingestion,
rather than a column that gets `+= 1`. An incremented column cannot be
repaired after a bug without somebody deciding what it should have been; a
count is right by construction, and the events behind it are the audit trail
for the number.

Counted **per recipient, not per event**: one address that bounces on three
messages is one bad address, and counting it three times would make a small
clean list look bought.

## Opens are recorded and are never an outcome

Apple Mail Privacy Protection pre-fetches images, so a recorded open may be a
machine in a data centre. §8.8 permits opens as a diagnostic and forbids them
as a headline, and `OUTCOME_EVENTS` — which contains `COMPLAINED` and
`UNSUBSCRIBED` and deliberately not `OPENED` — is what keeps that distinction
in code rather than in a docstring.

**No tracking pixel is injected.** Only provider-reported opens are ingested.
Adding invisible tracking to every message a customer sends is a decision
about their recipients' privacy that the product should not make on their
behalf, and the owner has already ruled out handling third parties' visitor
data.

## Verified

Against the live stack over HTTP, with a real Svix signature. Five attempts —
no signature, a forged signature, an hour-old replay, a body swapped after
signing, and a guessed token — all returned an identical `400`, stored zero
events and created zero suppressions. A correctly signed hard bounce stored
one event, suppressed the address with reason `bounced`, marked the person
bounced, moved the counter to 1, and the 3.1 guard then refused to send to
them. The provider's retry of the same event was a `200` with
`duplicates: 1` and no second effect.
