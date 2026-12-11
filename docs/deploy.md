# Deploying Bridgga to a server

One server, one domain, automatic HTTPS. Written for an InterServer VPS, but
nothing here is specific to it: any Linux machine with Docker works.

## What you need first

| You get | Used for |
|---|---|
| **A VPS** with Docker and the compose plugin. 4 GB RAM minimum; 2 GB will build slowly and may run out. | Everything. Shared hosting will not work: this is a Docker stack. |
| **A domain**, with an `A` record pointing at the VPS's IP | The address, and the TLS certificate |
| **A Resend API key**, with your domain verified in Resend | Signup verification and password reset. Without it nobody can finish signing up. |
| **An AI key** (OpenAI or Anthropic) | Real AI. Optional at first: `AI_PROVIDER=stub` runs the whole app with no spend. |

Not needed yet: the payment provider (billing is not built, Phase 4.8), a
Sentry account (optional), an AWS account (storage runs on the server).

## First deploy

```sh
# on the server
git clone <your repo> bridgga && cd bridgga
sh infra/scripts/setup-prod.sh bridgga.example.com you@example.com
nano infra/.env.prod          # fill in RESEND_API_KEY and the NEXT_PUBLIC_* lines
docker compose -f infra/docker-compose.prod.yml --env-file infra/.env.prod up -d --build
```

`setup-prod.sh` generates the Django secret, the credential-encryption key, the
database and storage passwords, and a random admin URL. It refuses to run
twice, because regenerating them breaks a running install.

First build takes several minutes. Then:

```sh
docker compose -f infra/docker-compose.prod.yml --env-file infra/.env.prod ps
docker compose -f infra/docker-compose.prod.yml --env-file infra/.env.prod logs caddy | tail
```

Caddy fetches the certificate on first request once DNS resolves. Visit
`https://your-domain/healthz`; `{"status":"ok"}` means the API is up.

Create the first admin:

```sh
docker compose -f infra/docker-compose.prod.yml --env-file infra/.env.prod \
  exec backend python manage.py createsuperuser
docker compose -f infra/docker-compose.prod.yml --env-file infra/.env.prod \
  exec backend python manage.py seed_plans
```

The admin lives at `https://your-domain/<ADMIN_URL_PREFIX>/` (see `.env.prod`).

## Set the public values before you build

The `NEXT_PUBLIC_*` lines in `.env.prod` (`NEXT_PUBLIC_SITE_URL`, the legal
entity and address, `NEXT_PUBLIC_CONTACT_EMAIL`, the hosting provider) are
baked into the web image **when it is built**, not read at start. The sitemap,
`robots.txt`, canonical links and share images are all made at build time.
If you change one, rebuild with `up -d --build`. If you leave
`NEXT_PUBLIC_SITE_URL` unset, every canonical and sitemap link points at the
wrong place and Google will index the wrong address.

## Getting found on Google

Nothing can force Google to index a site. You can make it easy and ask:

1. In Google Search Console, add your domain as a **Domain** property and
   verify it with the DNS record it gives you.
2. Under Sitemaps, submit `https://your-domain/sitemap.xml`.
3. Under URL Inspection, paste each public page and press **Request
   indexing**. There are eight: home, pricing, freelancers, website audit,
   trust, privacy, terms, acceptable use.
4. Expect days to weeks, not hours. A new domain with no links to it is slow.

Pages behind sign-in (dashboard, inbox, agent, pitch and so on) are marked
`noindex` and disallowed in `robots.txt` on purpose. They are private and
should never be in a search index. Google ignores IndexNow; Bing and others
use it.

For AI assistants, `https://your-domain/llms.txt` summarises what the product
does, and `robots.txt` names the common AI crawlers explicitly.

## Turning real AI on

Edit `.env.prod`: `AI_PROVIDER=openai` and `OPENAI_API_KEY=...` (or
`anthropic`), then `up -d` again. Every workspace is capped at $5/month by
default (ADR 0025), so a runaway cannot bill you silently.

If your OpenAI key cannot use the default standard model, set
`AI_MODEL_STANDARD` to one it can (for example `gpt-5.4-mini`); otherwise
every AI call fails with a 404. Websites per workspace follow the plan
(`seed_plans`); `DEFAULT_MAX_WEBSITES` (default 2) applies to a workspace with
no plan.

## Updating

```sh
git pull
docker compose -f infra/docker-compose.prod.yml --env-file infra/.env.prod up -d --build
```

Migrations run automatically, in the `backend` container only.

## Backups: read this

The `backup` service writes a compressed Postgres dump nightly to `BACKUP_DIR`
(default `infra/backups/`), keeping 14 days.

**That protects against a bad migration or a deleted row. It does not protect
against losing the server.** A backup on the machine that died is gone with it.
Copy the folder somewhere else (your own computer with `scp`/`rsync`, or a
bucket) on a schedule, before real customers sign up.

Not in the dump: uploaded files (the `storage_data` volume) and `.env.prod`.
**Keep a copy of `.env.prod` somewhere safe.** If `CREDENTIALS_ENCRYPTION_KEYS`
is lost, every stored mailbox password becomes unreadable and customers must
reconnect their mailboxes.

Restore:

```sh
gunzip -c infra/backups/bridgga-<stamp>.sql.gz | \
  docker compose -f infra/docker-compose.prod.yml --env-file infra/.env.prod \
  exec -T db psql -U bridgga bridgga
```

Test a restore once, on a spare database, before you need one.

## Honest limits of this setup

- **One server is one point of failure.** Fine for testers; not a promise to paying customers.
- **Storage is local disk.** Move to a managed S3-compatible bucket before uploads matter: change `AWS_S3_ENDPOINT_URL`, the keys and the bucket in the compose file.
- **The crawl worker is separate but not network-restricted.** It fetches customer-supplied URLs. The app blocks private addresses in code (`apps.intelligence.fetcher`); a firewall rule denying it access to internal networks would be a second layer.
- **Sending real cold email** needs the sending domain's SPF/DKIM/DMARC, which the `/integrations` page checks. Use a separate sending domain, not your main one.
- **Gmail/Microsoft mailboxes and calendars** need OAuth app verification at this domain. Not part of this deploy.
- **Webhooks** (replies, bounces, bookings) reach the server at `https://your-domain/api/v1/webhooks/...` once DNS and TLS work.

## Email (Resend)

The product's own mail (verification, password reset, invitations) goes out
through Resend's API when `RESEND_API_KEY` is set. In Resend, add and verify
your domain first (it gives you DNS records to add), then keep
`DEFAULT_FROM_EMAIL` on that domain, for example `Bridgga <no-reply@yourdomain>`.
A from-address on an unverified domain is rejected by Resend and signup will fail.

Customers' campaign mail does not use this. It goes out through each
customer's own mailbox.

## Payments (Bachs)

Billing works without payments being switched on: the Billing page loads, shows
the plans, and says paying is not set up. Turn it on when you are ready:

1. In Bachs, create a **sandbox** API key (starts `sk_sandbox_`) and a webhook
   endpoint pointing at `https://your-domain/api/v1/billing/webhooks/bachs`.
   Subscribe it to at least: `collection.succeeded`, `collection.failed`,
   `collection.underpaid`, `checkout.expired`, `payment_method.saved`, and the
   `refund.*` and `dispute.*` events.
2. Put the key in `BACHS_SECRET_KEY` and the endpoint's signing secret in
   `BACHS_WEBHOOK_SECRET` in `infra/.env.prod`, then `up -d` again.
3. **Run through it in the sandbox before using a live key:** upgrade a test
   workspace, pay with a test card, and watch the plan change. Then wait for (or
   force) a renewal and watch the saved card get charged.
4. Only then switch to a live key (`sk_live_`; Bachs needs your account verified).

**This integration was built from Bachs's documentation and tested against a
stand-in. It has never talked to Bachs.** Step 3 is not optional. Three things
to look for specifically:

- After the first payment the Billing page should show **"Card on file: ... ending
  1234"**. If it says no card is saved, Bachs's checkout object or card event
  has a shape we did not expect. Nothing breaks (renewals fall back to emailing a
  payment link) but it needs fixing before renewals can be automatic.
- Check `WebhookEvent` rows in the admin: any with outcome `unmatched` or
  `needs_review` are events we could not act on.
- Prices are USD placeholders in `seed_plans` (PRD section 68: validate them with
  real customers). Change them before real customers see them.

## Prospect discovery

Off by default. `PROSPECT_PROVIDER` takes the dotted path of a class implementing
`apps.leads.discovery.base.ProspectProvider`. Do not connect one until its licence has
been reviewed (PRD section 61). `PROSPECT_PROVIDER=sample` with `PROSPECT_ALLOW_SAMPLE=1`
returns invented companies; use it for demos only, never on a customer-facing host.
Limits: `DISCOVERY_MAX_PER_RUN` (100) and `DISCOVERY_DAILY_LIMIT` per organization (500).

## Gmail and Microsoft 365 sign-in

Off until configured. Register one OAuth app at each provider, with the redirect URI
`{PUBLIC_API_URL}/api/v1/messaging/oauth/callback`, then set
`MAIL_OAUTH_GOOGLE_CLIENT_ID` / `_SECRET` and `MAIL_OAUTH_MICROSOFT_CLIENT_ID` / `_SECRET`
(and `MAIL_OAUTH_MICROSOFT_TENANT` if not `common`).

- Google scope: `https://mail.google.com/` (restricted: verification and a security
  assessment are needed beyond 100 users; use "Testing" mode with named testers first).
- Microsoft scopes: `SMTP.Send`, `IMAP.AccessAsUser.All`, `offline_access`. A tenant admin
  may have to enable SMTP AUTH for the mailbox.
- First walk-through: connect your own mailbox, send one message to yourself, reply, and
  confirm the reply appears in the inbox within five minutes.

## Google and Microsoft calendar sign-in

Off until configured, and a separate app from the mail one. Redirect URI is the same,
`{PUBLIC_API_URL}/api/v1/messaging/oauth/callback`. Set `CALENDAR_OAUTH_GOOGLE_CLIENT_ID` /
`_SECRET` and `CALENDAR_OAUTH_MICROSOFT_CLIENT_ID` / `_SECRET` (and
`CALENDAR_OAUTH_MICROSOFT_TENANT` if not `common`).

- Google scope: `https://www.googleapis.com/auth/calendar.freebusy` (sensitive, not restricted).
- Microsoft scope: `Calendars.ReadBasic` and `offline_access`.
- First walk-through: connect your calendar on `/meetings`, add an event, run the
  `sync_calendars` task (or wait for the beat), and confirm that time disappears from
  your booking page.

