# 31. OAuth is a way to get a token, not a second send path

Date: 2026-12-06

## Status

Accepted. Built from Google's and Microsoft's documentation and tested with their
HTTP calls replaced. **Never run against either provider.**

## Context

Gmail and Microsoft 365 mailboxes could not be connected (Definition of Done items 14
and 19 caveats). A customer could only use an app password over SMTP. Most customers
have one of these two mailboxes, and Google is retiring app passwords for many accounts.

## Decision

- **Use the token as the password.** Both providers accept an OAuth access token for
  SMTP and IMAP through the XOAUTH2 mechanism. So OAuth only adds a way to obtain and
  refresh a token. Sending, reply reading, limits, warmup, headers and threading stay in
  the one existing code path. We did not write a Gmail API client and a Graph client.
- **Store the refresh token, encrypted, in the existing `secret_encrypted`.** Access
  tokens live an hour and sit only in the cache. A rotated refresh token (Microsoft)
  replaces the stored one.
- **The callback is open, so `state` is its authorisation.** It is signed, expires in
  ten minutes, is single use (a cache nonce), and names the organization and person that
  started it. A forged or replayed state does nothing. A callback can only attach a
  mailbox to the organization that began the flow.
- **A separate OAuth app from sign-in.** Google treats mail scopes as restricted and
  requires a security review. Sharing a client with login would tie sign-in to it.
  Settings: `MAIL_OAUTH_GOOGLE_*`, `MAIL_OAUTH_MICROSOFT_*`.
- **Unconfigured means unchanged.** With no client id the buttons are hidden and the
  providers behave as before (explicit refusal naming the SMTP route).
- **A new connection warms up**, and reconnecting an existing address keeps its limits
  and history, which is how a customer repairs a revoked mailbox.
- A token rejected once is dropped and refreshed once; rejected twice is an auth error
  shown on the mailbox.

## Consequences

- **Going live needs registrations nobody has done:** a Google Cloud OAuth client with
  the `https://mail.google.com/` scope (restricted; verification and a security
  assessment are required for more than 100 users), and a Microsoft Entra app with
  `SMTP.Send` and `IMAP.AccessAsUser.All`. The redirect URI is
  `{PUBLIC_API_URL}/api/v1/messaging/oauth/callback`.
- **Microsoft tenants can disable SMTP AUTH** per mailbox. That fails verification with
  the provider's message; the customer's admin must enable it.
- Calendar sync (item 19) is still not connected. It needs its own scopes and is a
  separate step.
