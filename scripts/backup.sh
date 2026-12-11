#!/usr/bin/env bash
# Back up Terminus: a PostgreSQL dump plus the uploads, into $TERMINUS_ROOT/backups/<timestamp>/.
# Keep a copy of .env somewhere safe too: without APP_SECRET and the passwords the dump is still
# restorable, but sessions are lost. The backups sit on the same disk as the data, so copy them off it.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a
# shellcheck source=/dev/null
source .env
set +a

# The uploads live inside data/uploads.img; unmounted, data/uploads is an empty NTFS directory.
if ! mountpoint -q "$TERMINUS_ROOT/data/uploads"; then
  echo "$TERMINUS_ROOT/data/uploads is not mounted; run sudo mount -a first." >&2
  exit 1
fi

dest="$TERMINUS_ROOT/backups/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$dest"

docker compose exec -T database pg_dump -U "$DATABASE_USER" -d "$DATABASE_NAME" --format=custom > "$dest/terminus.dump"
# lost+found belongs to the ext4 image, not to Terminus (and may be unreadable).
tar czf "$dest/uploads.tar.gz" --exclude=./lost+found -C "$TERMINUS_ROOT/data/uploads" .

echo "Backup written to $dest"
ls -lh "$dest"
