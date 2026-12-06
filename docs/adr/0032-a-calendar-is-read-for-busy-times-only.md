# 32. A calendar is read for busy times only

Date: 2026-12-06

## Status

Accepted. Built from Google's and Microsoft's documentation and tested with their HTTP
calls replaced. **Never run against either provider.**

## Context

Booking links offered declared hours unless a calendar was connected, and Google and
Microsoft calendars could not be connected (Definition of Done item 19). ADR 0031 added
OAuth for mailboxes; calendars need the same sign-in with much less access.

## Decision

- **Busy periods only.** Google: the `freeBusy` endpoint, scope
  `calendar.freebusy`. Microsoft: `calendarView` with `$select=start,end,showAs,isCancelled`,
  scope `Calendars.ReadBasic`. Neither returns titles, bodies or guests, which matches
  `Busy`, a start and an end and nothing else.
- **Same OAuth code, a separate app.** `messaging/oauth.py` takes a `purpose` (`mail` or
  `calendar`). Calendars use `CALENDAR_OAUTH_*`, so a grant for a calendar never carries
  Google's restricted mail scope, and sign-in review for one does not block the other.
  Token cache keys include the purpose, so a mailbox and a calendar with the same row id
  cannot read each other's token.
- **Connected only after a first read succeeds.** Otherwise availability would claim to
  have checked a calendar it could not read.
- **A partial read is never "free".** A Google error for the calendar, or a Microsoft
  calendar with more than ten pages of events, raises instead of returning a short list.
  A revoked grant sets the connection to "not working" with the reason, and the existing
  staleness rule then makes every slot list say it was not checked.
- **Availability is computed, not frozen.** `describe()` reports Google and Microsoft as
  available when their app is configured. Until then the "not connectable yet" card and
  its reason remain.
- Google and Microsoft calendars cannot be created through the plain form; only through
  sign-in.

## Consequences

- Booking a meeting does **not** write an event to the customer's calendar. That would need
  a write scope and is a separate decision.
- One calendar per sign-in: Google reads `primary`, Microsoft reads the default calendar.
- Going live needs two more registrations (Google Cloud, Microsoft Entra) with the redirect
  URI `{PUBLIC_API_URL}/api/v1/messaging/oauth/callback`. `calendar.freebusy` is a
  sensitive scope, so Google verification is lighter than for mail.
