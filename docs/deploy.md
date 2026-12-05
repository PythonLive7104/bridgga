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
nano infra/.env.prod          # fill in RESEND_API_KEY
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

## Turning real AI on

Edit `.env.prod`: `AI_PROVIDER=openai` and `OPENAI_API_KEY=...` (or
`anthropic`), then `up -d` again. Every workspace is capped at $5/month by
default (ADR 0025), so a runaway cannot bill you silently.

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
