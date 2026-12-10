#!/usr/bin/env bash
# Create .env from .env.example with freshly generated secrets. The file itself lives on pi-media at
# $TERMINUS_ROOT/config/.env and the repo checkout gets a .env symlink to it. Refuses to overwrite an
# existing one, because changing DATABASE_PASSWORD/KEYVALUE_PASSWORD after first start locks Terminus
# out of its data. Run scripts/setup-storage.sh first.
set -euo pipefail
cd "$(dirname "$0")/.."

root=$(sed -n 's/^TERMINUS_ROOT=//p' .env.example)
target="$root/config/.env"

if [[ -e .env || -L .env || -e $target ]]; then
  echo ".env or $target already exists; not overwriting." >&2
  exit 1
fi
if [[ ! -d $root/config ]]; then
  echo "$root/config does not exist; run scripts/setup-storage.sh first." >&2
  exit 1
fi

app_secret=$(openssl rand -hex 64)
db_password=$(openssl rand -hex 24)
kv_password=$(openssl rand -hex 24)

sed -e "s/^APP_SECRET=.*/APP_SECRET=${app_secret}/" \
    -e "s/^DATABASE_PASSWORD=.*/DATABASE_PASSWORD=${db_password}/" \
    -e "s/^KEYVALUE_PASSWORD=.*/KEYVALUE_PASSWORD=${kv_password}/" \
    .env.example > "$target"
ln -s "$target" .env
# No chmod 600: NTFS on pi-media cannot store Unix permissions.
echo "Wrote $target (symlinked as .env) with generated secrets. Check HANAMI_PORT and API_URI before starting."
