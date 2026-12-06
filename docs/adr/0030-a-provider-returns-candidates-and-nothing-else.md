# 30. A prospect provider returns candidates, and nothing else

Date: 2026-12-06

## Status

Accepted.

## Context

Definition of Done item 8 ("search for prospects") was partial: search worked, but a
new workspace was empty until the customer imported a list. Nothing found companies
the customer did not already have. PRD section 84 says not to build a database from
scratch and to start from licensed providers, so the product needs a seam for one.

No provider is contracted yet, so what gets built must be correct without one, and
must not pretend to be a real search.

## Decision

- **A provider is a small interface** (`apps/leads/discovery/base.py`): it takes
  `Criteria` and returns `Candidate`s. It is never given the ICP object, the
  organization or the database. What leaves the platform is industries, countries,
  size, technologies and a limit. The rationale and evidence stay home.
- **Everything it returns is untrusted.** Candidates go through `validate_row` and the
  same `upsert_company` and `create_lead` as an uploaded file, so a discovered company
  and an imported one deduplicate the same way. A second run enriches, never duplicates.
- **The platform owns the limits**, not the provider: a per-run cap and a daily cap per
  organization (`DISCOVERY_MAX_PER_RUN`, `DISCOVERY_DAILY_LIMIT`). A provider that
  returns more than asked is truncated.
- **No provider means no search.** `PROSPECT_PROVIDER` is blank by default and the
  screen says "no source is connected". Nothing is invented to fill the gap.
- **A provider with no usage licence is refused** (section 61). Its licence is stored on
  the `LeadSource` and on every company it creates.
- **Sample data is labelled and off by default.** `PROSPECT_PROVIDER=sample` returns
  made-up companies on reserved `.example` domains, and only runs with
  `PROSPECT_ALLOW_SAMPLE=1`. Runs are marked `is_sample` and the screen says so.
- **The provider is chosen by settings, never by a request.** The data licence is an
  operator decision.
- Every run is a `DiscoveryRun` row: provider, counts added, already known and
  rejected. It is exported with the customer's data.

## Consequences

- Closing item 8 for real needs one thing this ADR cannot supply: a contracted
  provider, a class implementing `search`, and a legal review of its terms.
- Searches are synchronous. Fine at 100 companies per run; a slow provider or a larger
  cap should move this to a queued task like imports.
- Discovery gives company records only. Contacts (people, emails) are not requested,
  because contact data is where the licence and consent questions are hardest.
