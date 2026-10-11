# ADR 0014 — Experiment arms are derived, not drawn

**Status:** Accepted
**Date:** 2026-10-11
**Phase:** 3.3h
**PRD:** §8.8, §8.9, §8.10

## Context

§8.10 requires every message to record which segment, offer and message
variant it belonged to, and makes this a core feature rather than a reporting
layer because **the recording cannot be added retroactively**. Which offer a
prospect received is unrecoverable if it was never stored.

Two design questions follow, and a third arrives from the other rules.

**How is an arm chosen?** Messages are planned lazily — one step at a time,
re-planned by whichever scheduler pass finds an enrolment with nothing
outstanding. So "pick an arm" happens repeatedly for the same person.

**Where is the arm stored?** The enrolment knows the segment and offer; the
step knows its variants. The message could read through both.

**What may the report say?** §8.10 wants outcomes. §8.8 forbids volume as a
headline. §8.9 forbids presenting an unmeasured thing as zero. Today no
outcome has a source: replies are Phase 3.8, the CRM §44 and revenue §46 are
Phase 4. The only number available is the one §8.8 bans.

## Decisions

### 1. Assignment is a pure function of the enrolment

`assignment.arm_index()` hashes the enrolment's `public_id` plus a dimension
name with SHA-256 and takes a modulus. Same enrolment, same arms, same answer
— in every process, after every restart.

**Not `random`.** A person would get variant A of step one and variant B of
step two, and the comparison would silently measure a mixture nobody designed.
Every individual row would look correct, which is what makes it dangerous.

**Not Python's `hash()`.** It is salted per process for strings, so it is
stable inside a test, stable inside one worker, and inconsistent across the
four workers actually running. That failure would not appear in CI.

**Not stored as a drawn value either.** A stored decision needs a write at
exactly the moment the arm is first needed, and every later code path has to
remember to read it rather than re-draw. Derivation has no such moment.

Two details that are easy to get wrong:

- The **dimension name is part of the key**. Without it, everybody in offer
  arm 0 would also be in variant arm 0, the two experiments would be perfectly
  correlated, and neither could be read alone.
- Options are **sorted by primary key before indexing**. Otherwise the arm a
  person lands in depends on the order the database returned rows, which is
  not guaranteed — a query-plan change would re-randomise a running
  experiment.

**Weighting is deliberately unsupported.** A 90/10 split is a way to run an
experiment whose answer has already been decided, and it needs several times
the sample for the same confidence. Even arms, or no experiment.

### 2. The arm is copied onto the message, not read through

`Message.segment`, `Message.offer` and `Message.variant` are written at plan
time. Reading through the enrolment would be less storage and a worse record:
if somebody moves an enrolment to a different offer next month, what was
already sent must keep saying what it actually was. Same reasoning as
`to_address` and the stored body.

Consequently a dimension with messages against it **cannot be deleted** —
`guard_dimension_delete` refuses. An arm whose label is gone is an arm that
cannot be compared, and it would be a silent loss: the messages would still be
there, just unattributable. Deactivation is the supported move.

A variant also **cannot be added once messages exist for that step**. A third
arm introduced halfway through is exposed to a different week, a different
mailbox warmup state and a different audience remainder, so the comparison
would be between those things as much as between the copy.

### 3. The report reports what it does not know

`available_outcomes()` is the single place that decides which metrics are real,
and `OUTCOME_SOURCES` names what would make each one available. An outcome
with no source is `None` — never `0`.

`replied` is reported as unavailable while nothing feeds it, even though the
field exists. A column of zeros reads as "nobody replied" when it means "we
were not listening", and those are opposite conclusions.

`ranked()` **never sorts by `sent`**. With no primary metric it sorts
alphabetically by label: arbitrary, but *stably* arbitrary and visibly
unrelated to performance. The first implementation returned rows in database
order, so two runs could disagree and a caller could not tell an arbitrary
order from a meaningful one.

`summarise()` leads with the caveat when every arm is under
`MIN_SAMPLE_PER_ARM`. §8.8's reasoning is that the most prominent thing gets
acted on, and that applies to the first clause of a sentence as much as to the
biggest number on a dashboard — "X leads at 100.0%" followed by a hedge is a
result somebody quotes without the hedge.

`MIN_SAMPLE_PER_ARM` is 30. It is not a significance test; it is the floor
under which running one is not worth it. The directional label is computed
from it, never chosen by whoever is reporting (§8.10).

## Consequences

- Capture ships now; attribution ships with the CRM and revenue chain. §8.10
  permits the split in that direction only, and `OUTCOME_SOURCES` is the list
  of what is still owed.
- As each phase lands, one entry in `available_outcomes()` flips and the report
  starts answering more. Nothing else changes, and no screen can present a
  zero as a finding in the meantime.
- A step with no variants uses its own subject and body, so variants are
  opt-in and every campaign built before this keeps working.
- A step *with* variants ignores its own text entirely. Per-field fallback
  would let a half-filled variant mix two pieces of copy, and "which message
  won" would be answered about a message nobody wrote.

## Alternatives rejected

**Store the assignment at enrolment for all dimensions, including variants.**
Variants belong to steps, and steps can be added after enrolment, so there is
no moment at which all the assignments are knowable.

**Let the report rank by volume with a caveat.** Tried in the first draft of
the summary. A leaderboard is read as a leaderboard; the caveat is the part
that gets dropped when somebody retypes the number.
