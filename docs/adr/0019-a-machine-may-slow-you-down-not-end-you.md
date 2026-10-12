# ADR 0019 — A machine may slow a customer down; it may not end their business

**Status:** Accepted
**Date:** 2026-10-12
**Phase:** 3.10
**PRD:** §64 (abuse prevention), §8.9 (claims, not facts), §63 (opt-out)

## Context

§64 lists seven things to detect and six actions to take, as two flat lists.
It does not say which action follows which detection, or which of them a
machine may take on its own. Those are the decisions.

The stakes point in both directions. Not acting on a 0.6% complaint rate
costs a sending domain — and on a shared provider IP, somebody else's domain
too. Acting wrongly stops a customer's business on a Tuesday for a reason
nobody can explain.

## Decision

**Automatic: warn, throttle, pause. Human only: identity verification,
account review, suspension.**

The line is not severity. It is reversibility.

A pause is undone in one click, so a false positive costs a delay. A
suspension is not reversible in the way that matters: the customer has
already told their team the product broke, and unsuspending them does not
undo that conversation.

`apply()` enforces this as a precondition, not a convention:

```python
if user is None and action not in AUTOMATIC_ACTIONS:
    raise ValueError(f"{action} needs a person. ...")
```

A future caller cannot suspend somebody by forgetting to pass a name.

`AUTOMATIC_RESPONSE` maps each kind to the one action it justifies, and a
kind with no entry is warned about and nothing more — so adding a detector
cannot accidentally start pausing people.

## Two thresholds for every rate, and the reason is sample size

A rate worth **mentioning** is not a rate worth **stopping** somebody over.

Gmail's published guidance is to stay under 0.3% complaints and never reach
0.5%. But at fifty messages sent, 0.3% is *one person*. Pausing a campaign
because one recipient clicked a button would make the feature resented and
then switched off, which protects nobody.

So warning uses the published rate with a floor of 50 sent; stopping needs
0.5% **and** 200 sent, or 10% bounces **and** 100 sent.

Plus one absolute rule, which no rate can express: **five complaints in 24
hours pauses sending** whatever the percentage says. Five people complaining
in one day means something is wrong that a large denominator hides. Verified
at 100,000 sent — a rate of 0.005%, under every threshold — and it still
paused.

## Each detector checks something mechanical

None of them decides whether a message "is spam". A judgement dressed as a
finding is precisely what §8.9 forbids, and this is the module most tempted
by it.

A shortened link is a fact: it hides the destination from the recipient *and*
from anybody reviewing the campaign. A punycode host is a fact. "Verify your
password" in a cold sales email is a fact. "This looks spammy" is an opinion,
and the product has no business pausing a campaign over one.

The sharpest line is on urgency. "Our pilot slots close within 24 hours" is
an ordinary sentence, so urgency alone is **not** a finding. It counts only
alongside a credential request or a link, which is the shape of an actual
phishing attempt. A test pins ordinary sales copy producing nothing, and if
that ever fails the detector has become a spam classifier.

## Pausing happens at the level the problem is at

A complaint rate belongs to a mailbox, so the mailbox is paused and the
customer's other mailboxes keep working. Repeated opt-out violations belong
to the organization, because the stale list is theirs rather than one
mailbox's — and they **throttle** rather than stop, because the guard already
blocks every one of those sends and nobody is being harmed while somebody
reconciles the list.

Pausing more than the problem requires is its own kind of false positive.

## Content before launch, rates while running

A link cannot become malicious after it is sent, and a campaign stopped
mid-flight has already put the message in somebody's inbox. So link and
content checks run in 3.5's pre-launch panel, where **critical** findings
block and **serious** ones warn. A complaint rate only exists once mail has
gone out, so rate checks run on a schedule and can stop something already
running.

Variants are checked too, or an arm nobody read goes out unchecked.

## Every action says who took it

`EnforcementAction.applied_by` is null for an automatic action and a user for
a human one. A customer asking "who stopped my campaign?" gets either a name
or "we did, automatically, and here is the measurement". Both are answers;
"it just stopped" is not — which is also why the scheduler reads
`is_sending_paused()` rather than inferring it from mailbox status, so the
reason travels with the refusal.

Findings carry their `evidence`. "Your complaint rate is too high" without
the numbers is an accusation.

## Findings do not flood, and they close

Uniqueness is on `(organization, kind, fingerprint)`, and the fingerprint
excludes the numbers — a rate moving from 0.6% to 0.7% is the same problem,
and including the figure would open a new finding every tick. A repeat bumps
`times_seen` and refreshes the detail.

A sweep closes findings whose condition no longer holds, or the panel shows
problems the customer already fixed and people learn to ignore the panel. It
does **not** revert the actions: the thing that cleared the rate might have
been the pause, so undoing it is a person's decision. Content findings are
never auto-closed, because a shortened link does not stop being one because a
sweep ran.

A dismissed finding is kept rather than deleted. A detector that keeps being
dismissed on the same condition is a detector that is wrong, and that is only
visible if the dismissals are still there.

## Reverting restores PENDING, not CONNECTED

Undoing a pause returns a mailbox to `PENDING`, not `CONNECTED`. The
credential was proved before the pause, but 3.2's rule is that a mailbox is
connected only when something proved it — and the domain or the list may have
changed in the meantime. Re-verifying is one request.

## Suspicious signups never block

Real people use forwarding services and real agencies run several workspaces.
Every signal here is circumstantial, so the most it produces is a review
request — never a block at signup, which would lock out real customers, and
never an automatic anything. `SUSPICIOUS_SIGNUP` is deliberately absent from
`AUTOMATIC_RESPONSE`.

## Verified

Against the workspace, end to end. Ordinary sales copy and a bare deadline
both came back clean. A shortener warned; an IP host, the `@` trick, a
credential request and a bank impersonation were all critical, and the two in
a real campaign blocked its launch. One complaint in fifty produced a notice;
three in four hundred produced a pause. The sweep paused the mailbox and
recorded that nobody did it. The scheduler then held the message and reported
the complaint rate as the reason. `SUSPENDED` raised. A person reverted it and
the mailbox returned to `pending`.
