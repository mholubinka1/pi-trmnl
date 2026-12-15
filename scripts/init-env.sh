#!/usr/bin/env bash
# Create .env from .env.example with freshly generated secrets, in ~/pi-trmnl on the SD card with
# mode 600 (pi-media is NTFS and cannot keep it private). Refuses to overwrite an existing one, because
# changing DATABASE_PASSWORD/KEYVALUE_PASSWORD after first start locks Terminus out of its data.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -e .env || -L .env ]]; then
  echo ".env already exists; not overwriting." >&2
  exit 1
fi

app_secret=$(openssl rand -hex 64)
db_password=$(openssl rand -hex 24)
kv_password=$(openssl rand -hex 24)

umask 077
sed -e "s/^APP_SECRET=.*/APP_SECRET=${app_secret}/" \
    -e "s/^DATABASE_PASSWORD=.*/DATABASE_PASSWORD=${db_password}/" \
    -e "s/^KEYVALUE_PASSWORD=.*/KEYVALUE_PASSWORD=${kv_password}/" \
    .env.example > .env
chmod 600 .env
echo "Wrote .env with generated secrets. Check HANAMI_PORT and API_URI, and set DOCKERHUB_USERNAME, before starting."
