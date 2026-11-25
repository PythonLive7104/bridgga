# 20. A label sorts an inbox; it does not decide

Date: 2026-11-24

## Status

Accepted.

## Context

PRD §42 asks for twelve labels on every inbound reply: `interested`,
`meeting_request`, `question`, `objection`, `not_interested`, `unsubscribe`,
`wrong_person`, `out_of_office`, `referral`, `spam`, `angry`, `unclear`.

The obvious build is a routing engine. The label arrives, and the platform
acts on it: stop the sequence on `not_interested`, resume it after the date in
an `out_of_office`, suppress on `unsubscribe`, disqualify the lead on
`wrong_person`, skip the inbox for `spam`. Every one of those is a sentence a
product page would happily print.

Each of them is also a consequential decision taken on a model's reading of
one sentence. "No budget this quarter" is `objection` or `not_interested`
depending on how you read it, and the two readings disagree about whether a
prospect is finished. A model that reads it the second way retires somebody
who has just said when to come back — and the customer never learns that,
because a lead quietly not being followed up looks exactly like a lead that
was followed up and said no.

Phase 3 had already settled the general shape of this question twice. ADR 0017
decided that a reply is not whatever arrives: the facts that act on a sequence
are headers and a Message-ID we generated, not an interpretation. ADR 0019
decided that a machine may slow a customer down and not end their business.
§8.9 requires evidence and confidence wherever an AI claim appears.

So the question for 4.1 was not whether to classify. It was what a label is
allowed to do.

## Decision

**A label is stored, shown and sorted on. It is not acted on.**

Everything that happens to a reply happens in `inbound.apply_effects`, before
the classifier runs, and on facts:

| Effect | Decided by |
|---|---|
| Suppress the sender | an opt-out phrase matched in the text they wrote |
| Stop the sequence | a human reply matched to a Message-ID we generated |
| Move the lead to engaged | a human reply arrived |

A reply that arrives while the AI provider is down still suppresses, still
stops its sequence, still appears in the unified inbox. The label is missing
and the row says so.

Three consequences follow, and each was a real option rejected:

1. **Classification runs out of band.** A provider posting an inbound webhook
   wants a 200 in a few seconds. A paid model call inside that handler turns
   somebody else's timeout into our lost reply, and the retry re-charges it.
   Dispatched with `transaction.on_commit`, because the worker is handed a
   primary key and looks the row up itself — a task dispatched inside the
   creating transaction races it, and on a fast broker the worker wins and
   finds nothing.
2. **No label resumes a sequence.** Reading `out_of_office` and restarting
   the follow-ups would be a machine restarting outbound mail on an opinion.
   The label and the date are shown to a person, who decides.
3. **No label retires a lead.** `not_interested` and `wrong_person` move
   nothing. The salesperson looking at the thread moves it.

### The one exception, and why it is only one direction

The model may **add** a suppression. It may never remove one.

The deterministic opt-out detector is conservative on purpose.
`tests/test_replies.py` carries a standing xfail for *"How does your
unsubscribe handling work for our own campaigns?"* — to a regular expression,
a bare mention of the word is indistinguishable from a request. The cost of
guessing wrong there is suppressing a prospect for asking a question about the
product.

A model reads that correctly, and it also reads *"I would rather not receive
these, could you take me off whatever list this came from"*, which no
practical pattern catches. So when the model flags an opt-out the regex
missed, the address is suppressed, recorded with the model's reasoning as
evidence and the source named as `reply classifier` so it is never mistaken
for a click.

The asymmetry is the entire design:

- a missed request is a compliance breach (§63)
- an invented one costs one prospect

There is no code path in `apps/messaging/classification.py` that lifts a
suppression, and `compliance.suppress` keeps the earliest date and the
original reason when an entry exists, so a later model opinion cannot soften
what somebody actually asked for.

### Two labels are free

An automatic reply is labelled `out_of_office` from its own headers, with no
model call: `detect_machine` has already read `Auto-Submitted`, `X-Autoreply`
and the precedence header, and paying a model to restate a header is paying
for a fact we have — on the highest-volume message type in the product. A
reply with no text of its own after quote stripping is `unclear` for the same
reason, at high confidence, because "this is unclear" is something we are sure
of.

### `Conversation.latest_category` is denormalised

The rest of the conversation layer refuses to denormalise — `briefing.thread`
merges two queries rather than keeping a foreign key in step, because a
backfill is a thing that can be half done.

The trade is different for the inbox's label filter. Filtering a thousand
threads by the label on each thread's newest reply needs a correlated subquery
per row, on the one screen in the product that is read all day. It is safe
here because there is exactly one writer: the classifier sets the reply's
label and the conversation's in the same transaction, and the write is guarded
on arrival time rather than assuming the task that finished last is about the
reply that arrived last.

## The confusion matrix, and what CI can honestly assert

§42's build item asked for "a labeled eval set and a confusion matrix in CI".
Both exist. The second needed a decision.

CI runs the eval harness against the stub provider, which builds a
schema-valid placeholder from the output schema. For an enum that is the first
member, so the stub answers `interested` to all 43 labelled cases. A confusion matrix
over that is one column, and its accuracy is 9%.

Printing 9% in a CI log would be reporting a measurement nobody took. §8.9
forbids exactly that, and ADR 0009 already settled the general case: an
unmeasured thing is not zero. So:

- `ConfusionMatrix.measures_accuracy` is False for the stub, and every
  renderer prints `ACCURACY NOT MEASURED` with the reason instead of a
  number. Recall, precision and the costly-confusion report are withheld
  entirely rather than printed as zeros.
- **What CI asserts is coverage and machinery**, which are real properties of
  the committed set and do not need a model: every one of the twelve labels
  has at least three cases, every case asserts the opt-out flag in both
  directions, and the matrix arithmetic is correct against a scripted
  provider whose answers the test chose.
- **Accuracy is measured against a real provider** by the `live_ai` test,
  which gates on a floor per label and on the costly confusions being empty.
  It costs money and runs on request, like the other seventeen live tests.

A case with no single right answer carries no gold label, is excluded from
every count, and is reported as excluded. `angry_threatens_to_report` —
"stop contacting me or I will report this as spam" — is defensibly `angry` and
defensibly `unsubscribe`, and asserting either would be asserting a coin toss.
It still asserts the opt-out flag, which is the reason it exists.

`COSTLY_CONFUSIONS` names the pairs whose confusion is a product failure
rather than a scoring one, directionally, with what each costs. They are
reported above the grid, because nobody finds them by scanning a twelve-by-
twelve matrix.

## Consequences

A customer whose AI provider is down loses labels and loses nothing else.

A label is never the reason something happened, which means the inbox can be
wrong about a reply without the campaign being wrong about it. That is the
point, and it is also the cost: the product does not get the demo-friendly
"it handles replies for you" behaviour. §41 puts autonomous replying behind an
approved knowledge base, a communication policy and an audit trail, which is
Phase 7. Routing on labels belongs behind the same three things.

Four of the twelve labels — `spam`, `angry`, `unclear` and `question` — had no
eval case at all before this phase. Nothing would have caught the prompt
getting worse at them, and the pass rate would not have moved. Coverage is now
a test rather than an intention.
