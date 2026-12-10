#!/usr/bin/env bash
# Back up Terminus: a PostgreSQL dump plus the uploads volume, into ./backups/<timestamp>/.
# Keep a copy of .env somewhere safe too: without APP_SECRET and the passwords the dump is still
# restorable, but sessions are lost.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a

dest="backups/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$dest"

docker compose exec -T database pg_dump -U "$DATABASE_USER" -d "$DATABASE_NAME" --format=custom > "$dest/terminus.dump"
docker run --rm -v terminus_web-uploads:/data:ro -v "$PWD/$dest":/backup alpine \
  tar czf /backup/uploads.tar.gz -C /data .

echo "Backup written to $dest"
ls -lh "$dest"
