# 29. The advisor counts, and the model only puts it into words

Date: 2026-12-05

## Status

Accepted.

## Context

PRD section 48: a user asks "Why aren't I getting customers?" and the AI returns a
diagnosis, evidence, recommendations, expected impact and experiment suggestions.
It is also the last unbuilt item of the section 135 Definition of Done.

The obvious build is to hand a model the customer's numbers and ask. That produces
a fluent, confident paragraph whether or not the numbers support one, and a
customer cannot tell which. This product's rule everywhere else is that a claim
must be checkable (8.9: unmeasured is not zero). An advisor that can invent a
cause breaks it at the one place a customer is most inclined to believe it.

## Decision

### Four layers, and only the last may be a model

1. **Evidence** (`evidence.py`): counts of rows in the customer's own workspace.
2. **Findings** (`diagnose.py`): fixed rules over those counts. A finding states
   the figures behind it and the rule that fired. No model writes one.
3. **Advice** (`playbook.py`): written once by people, one entry per finding,
   with an optional experiment (hypothesis, change, measure).
4. **Wording** (`agent.py`): a model may reword the summary and the advice for
   this business and say which matters most.

### The model's output is checked

It may cite only finding ids it was given. Any number in its wording that does not
already appear in the findings causes that wording to be discarded and the
playbook's used instead; the report says how many pieces were dropped. The prompt
forbids benchmarks, targets and forecasts, and the check enforces it, because a
prompt is a request and a check is a guarantee.

### Too little data is an answer

Each rule has a minimum sample (50 sends for a rate, 10 classified replies for a
reply mix, 5 meetings for attendance). Below it the rule does not run and the
report lists what is missing and how much more is needed. Nothing is diagnosed
from twelve messages.

### The earliest break sorts first

A bad list makes every later number look worse. Within a severity, findings sort
by position in the sequence: audience, delivery, message, replies, follow-up,
meetings, closing.

### "Expected impact" is arithmetic, never a forecast

The PRD asks for expected impact. The product cannot know what a change will do,
and "+30% replies" is a number a customer would plan around. So impact is only
what their own figures imply (sends lost to bounces, interested replies with no
opportunity) and says "Not estimated" otherwise. The one rate-based line says it
is arithmetic on their volume and not a prediction.

### Thresholds are rules of thumb and are labelled so

There is no benchmark of the customer's market in this product. Each finding
prints its rule. The report lists what is *not* assessed: the website, pricing
(recorded nowhere), and the market.

### It degrades, and it is cheap

With no model, over budget (ADR 0025) or a failing provider, the report is the
same report in the playbook's words. In setup mode (nothing sent yet) and when
no rule fires, no model is called at all. An unchanged workspace gets its saved
report back for 24 hours, keyed on a hash of the evidence, at no cost.
Starting a report needs `campaign.manage` since it can spend AI budget; reading
the last one needs only `analytics.view`.

## Not built

- **Website and pricing analysis.** Named as not assessed, not guessed at.
- **Per-campaign or per-variant diagnosis.** The findings are workspace-wide.
- **Free-text questions.** The question is fixed. Accepting arbitrary text would
  put untrusted input in front of the model for little gain.
- **Evaluation of the wording against a real model.** The checks are tested;
  how good the real model's sentences are has not been measured.

## Consequences

The advisor is only as good as its rules, which are few and blunt. That is the
intended trade: a short list of things that are true beats a long essay that
sounds right. Adding a finding is one rule, one playbook entry, and a test that
fires it.
