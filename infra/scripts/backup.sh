#!/bin/sh
# Nightly Postgres dump, run by the `backup` service.
#
# What this protects against: a bad migration, a deleted row, a corrupted
# volume. What it does NOT protect against: losing this server. A backup on
# the machine that failed is a note saying where the data used to be.
# Set BACKUP_DIR to a mounted disk, and copy /backups off the host (docs/deploy.md).
#
# Uploaded files in the storage volume are not in this dump.
set -eu

KEEP_DAYS="${KEEP_DAYS:-14}"
mkdir -p /backups

while true; do
    stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    out="/backups/bridgga-$stamp.sql.gz"
    tmp="$out.partial"
    # Written under a different name and renamed once complete, so a crash
    # mid-dump never leaves a file that looks like a good backup.
    if pg_dump --no-owner --clean --if-exists | gzip > "$tmp" && [ -s "$tmp" ]; then
        mv "$tmp" "$out"
        echo "backup: wrote $out"
    else
        rm -f "$tmp"
        echo "backup: FAILED at $stamp" >&2
    fi
    find /backups -name 'bridgga-*.sql.gz' -mtime +"$KEEP_DAYS" -delete
    # Sleep until about 02:30 UTC tomorrow.
    now="$(date -u +%s)"
    next="$(date -u -d 'tomorrow 02:30' +%s 2>/dev/null || echo $((now + 86400)))"
    sleep $((next - now))
done
