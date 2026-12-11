#!/bin/sh
# First-time setup: generates every secret and writes infra/.env.prod plus the
# storage identity file. Run it once, on the server.
#
#   sh infra/scripts/setup-prod.sh bridgga.example.com you@example.com
#
# It refuses to overwrite an existing .env.prod. Regenerating
# CREDENTIALS_ENCRYPTION_KEYS would make every stored mailbox password
# unreadable, and regenerating the database password would lock the app out.
set -eu

DOMAIN="${1:?usage: setup-prod.sh <domain> <acme-email>}"
ACME_EMAIL="${2:?usage: setup-prod.sh <domain> <acme-email>}"
cd "$(dirname "$0")/.."

[ -e .env.prod ] && { echo "infra/.env.prod already exists; not overwriting." >&2; exit 1; }
command -v openssl >/dev/null || { echo "openssl is required" >&2; exit 1; }

rand() { openssl rand -hex "$1"; }
# A Fernet key is 32 random bytes, url-safe base64.
fernet() { openssl rand -base64 32 | tr '+/' '-_' | tr -d '\n'; }

S3_ACCESS_KEY="$(rand 10)"
S3_SECRET_KEY="$(rand 24)"

umask 077
cat > .env.prod <<ENV
# Written by setup-prod.sh. Secret. Back it up somewhere safe: losing
# CREDENTIALS_ENCRYPTION_KEYS loses every stored mailbox password.
DOMAIN=$DOMAIN
ACME_EMAIL=$ACME_EMAIL

DJANGO_SECRET_KEY=$(rand 40)
CREDENTIALS_ENCRYPTION_KEYS=$(fernet)
ADMIN_URL_PREFIX=admin-$(rand 6)
POSTGRES_PASSWORD=$(rand 24)
S3_ACCESS_KEY=$S3_ACCESS_KEY
S3_SECRET_KEY=$S3_SECRET_KEY

# ---- You fill these in (see docs/deploy.md) ----
# Resend API key (signup verification, password reset, invites). The sending
# domain must be verified in Resend, and DEFAULT_FROM_EMAIL must be on it.
RESEND_API_KEY=

# Shown on the public legal pages and in the site's search listings. Fill these
# in BEFORE the first build: they are baked into the pages when the web image is
# built, so changing them later means rebuilding (up -d --build). A blank value
# leaves that line off the page rather than printing a placeholder.
NEXT_PUBLIC_LEGAL_ENTITY=
NEXT_PUBLIC_LEGAL_ADDRESS=
NEXT_PUBLIC_CONTACT_EMAIL=
NEXT_PUBLIC_HOSTING_PROVIDER=

# Only if you use SMTP instead of Resend (leave RESEND_API_KEY empty then).
EMAIL_HOST=
EMAIL_PORT=587
EMAIL_HOST_USER=
EMAIL_HOST_PASSWORD=
DEFAULT_FROM_EMAIL=Bridgga <no-reply@$DOMAIN>

# stub = no real AI, no spend. openai or anthropic needs the matching key.
AI_PROVIDER=stub
OPENAI_API_KEY=
ANTHROPIC_API_KEY=

# Payments (Bachs). Leave empty until you have them; the app runs without.
# Start with a sandbox key (sk_sandbox_...) and its webhook secret. The key's
# prefix decides sandbox or live. Webhook URL to give Bachs:
#   https://$DOMAIN/api/v1/billing/webhooks/bachs
BACHS_SECRET_KEY=
BACHS_WEBHOOK_SECRET=

# Optional.
SENTRY_DSN=
BACKUP_DIR=./backups
BACKUP_KEEP_DAYS=14
ENV

cat > seaweedfs/s3.prod.json <<JSON
{
  "identities": [
    {
      "name": "bridgga",
      "credentials": [{ "accessKey": "$S3_ACCESS_KEY", "secretKey": "$S3_SECRET_KEY" }],
      "actions": ["Admin", "Read", "Write", "List", "Tagging"]
    }
  ]
}
JSON

echo "Wrote infra/.env.prod and infra/seaweedfs/s3.prod.json."
echo "Next: fill in EMAIL_* and (when ready) AI_PROVIDER + key, then start the stack."
