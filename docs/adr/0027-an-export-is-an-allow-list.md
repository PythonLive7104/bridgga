# 27. An export is an allow-list, a deletion is a loop, and something has to run them

Date: 2026-12-05

## Status

Accepted.

## Context

PRD sections 120-122 ask for retention policies, deletion with a grace period
and an asynchronous export. Testers will hand over real prospect data and will
expect to be able to take it back or have it gone.

Building this exposed a larger problem: **no Celery beat schedule existed.**
Every sweeper in the codebase (the campaign sender, the reply sync, the reply
classifier, meeting reminders, snapshots, the abuse sweep) was written against
"the next beat tick", and no tick was ever configured. A deployed instance
would have sent no mail and noticed no replies. Tests call these functions
directly, so none of them could have caught it.

## Decision

### The export names what it includes

`EXPORTED` lists what the customer receives. `EXCLUDED` lists what they do not,
each with a reason that is shown to them. A test fails if a tenant model is in
neither, so a new model forces a decision instead of being silently left out of
the export for a year, or silently shipped in it.

Fields whose names say secret, token, password, credential or encrypted are
removed from every model, and a test checks the file for a stored secret by
value as well as by name. Relations are written as `public_id` (or a person's
email), because an internal integer means nothing outside this database.

Excluded, with reasons on screen: AI job logs (full prompts), the audit log
(other people's IP addresses), trust-and-safety records, calendar credentials,
invitations (single-use tokens), reminder queues and notifications.

The ZIP is streamed one table at a time so memory does not grow with the
workspace, stored privately, downloaded **through the API** so the caller's role
is checked, and deleted after 7 days. One export runs at a time per workspace.

### Deletion has a name to type, a grace period, and a loop

- The owner types the workspace's name. 14 days' grace, cancellable, and the
  workspace keeps working meanwhile; pausing it would be a consequence nobody
  asked for. Everyone in the workspace can see that deletion is scheduled.
- **Credentials are wiped and committed first**, in their own transaction, so a
  failure later never leaves a secret behind. A test breaks the deletion on
  purpose and asserts the mailbox secret is already gone.
- **It is a loop, not `organization.delete()`.** Several foreign keys are
  `PROTECT` deliberately. Each tenant model is cleared in passes, retrying
  what a protecting row still holds; a pass with no progress raises instead of
  leaving a half-deleted tenant. A test fills **every** tenant table in two
  workspaces, deletes one, and asserts zero rows remain in it and none changed
  in the other.
- **A receipt survives.** `DeletionReceipt` is not tenant-owned: name, requester,
  dates and per-table counts, never content. That is the "minimum legally
  required record". No invoices exist yet; when billing is built, tax records
  must be kept and this ADR needs a line saying so.

### A person's login is anonymized, not deleted

Other people's records point at a user (a deal's owner, a task's assignee).
Deleting the row would cascade through their work or be refused. So the login
is closed: memberships removed, name and email replaced, password made
unusable, audit rows scrubbed of the email. Refused while the person is the only
owner of a workspace, because that would orphan it.

Teammates' accounts are **not** deleted when a workspace is: a person may
belong to several.

### The schedule

`CELERY_BEAT_SCHEDULE` now lists twelve tasks. Two tests: every entry names a
task that exists, and the tasks whose absence would silently stop the product
(sending, reply sync, classification, reminders, snapshots, deletions) are
on it. Intervals are judgement calls (sending every minute, replies every five)
and can be tuned without a migration.

## Not built

- **Retention policies (§120).** Configurable per-table retention is not
  implemented. The export and deletion are what a customer can ask for today.
  The existing `max_retention_days` on regional policies is informational.
- **Export of "conversations where permitted".** Included in full: the
  workspace's own mail is its data. A per-contact permission model does not exist.

## Consequences

Deleting is slow and loop-shaped on purpose. A workspace with millions of rows
will take minutes in a single transaction; if that becomes a problem the loop
can batch, and the test that fills every table is what will say whether it still
works.
