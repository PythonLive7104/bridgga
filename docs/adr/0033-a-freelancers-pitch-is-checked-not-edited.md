# 33. A freelancer's pitch is checked, not edited

Date: 2026-12-11

## Status

Accepted. Tested with the model replaced. **Never judged against a live model**: four eval
cases exist (`apps/ai/evals/pitch_cases.py`) and have not been run.

## Context

Freelancers have portfolio sites and need work. A pitch to a job post goes out under their
own name. The worst thing it can do is claim something they cannot back up: a result they
never delivered, "five years of experience" nobody counted, a client they never had. A model
asked to win a job reaches for all three.

## Decision

- **Only the freelancer's own words count as proof.** Services, rates, availability and past
  results are typed by the freelancer on `CompanyProfile` and are not in `AI_FIELDS`, so no
  analysis can fill or overwrite them. With no results listed, the agents are told to claim none.
- **The draft is checked in code and thrown away whole.** Every result it cites must be a
  listed result, word for word. Every phrase it says it answered must be in the post. Any
  figure, "N years" or "many clients" must already be in the post or the freelancer's details.
  No specific meeting time, no "attached", no price or guarantee. A pitch with its lie deleted
  is a pitch nobody wrote, so it is rejected, not repaired (same rule as ADR 0020's replies).
- **A weak fit says so.** The draft carries a `fit` and a reason. "Not for you" with no
  message is a valid answer.
- **Nothing is sent and nothing is stored.** One paid call, returned to a screen. A test
  asserts there is no send endpoint.

## Consequences

- A pitch is sometimes refused when the model was only being warm. That is cheaper than one
  that overclaims.
- The experience check is a pattern ("8 years", "several clients"). It will miss a claim
  phrased some other way. The eval cases are where that gets measured.
