# pi-trmnl

Self-hosted [Terminus](https://github.com/usetrmnl/byos_hanami) (TRMNL's "bring your own server") on the
Raspberry Pi `pi-desktop` (192.168.0.10, Pi 4B 4 GB, Debian 12, arm64), for an e-ink display built from an
old Kindle.

| | |
|---|---|
| Web UI / device API | http://192.168.0.10:2300 |
| Deployed at | `~/pi-trmnl` on the Pi |
| Containers | `terminus-web-1`, `terminus-worker-1`, `terminus-database-1` (PostgreSQL), `terminus-keyvalue-1` (Valkey) |
| Config, data, logs, backups | `/mnt/media/pi-media/containers/terminus/` on the pi-media USB disk (see [Storage layout](#storage-layout)) |

PostgreSQL and Valkey are only reachable inside the compose network; nothing but port 2300 is published.
Pi-hole runs on a different host (192.168.0.50) and is not touched by this stack.

## Files

- `docker-compose.yml` – the stack, adapted from upstream's `compose.yml` (pinned version, no DB ports, smaller
  memory limits, data and logs on pi-media).
- `.env.example` – settings template. The real `.env` holds secrets, lives on the SD card at `~/pi-trmnl/.env` (mode 600) and is git-ignored.
- `scripts/setup-storage.sh` – creates the pi-media directory layout and the PostgreSQL disk image + fstab entry.
- `scripts/init-env.sh` – creates `.env` with generated secrets (won't overwrite an existing one).
- `scripts/backup.sh` – dumps the database and uploads to `$TERMINUS_ROOT/backups/<timestamp>/`.

## Storage layout

Nothing but the repo checkout and two small caches is on the SD card. Everything else is under
`TERMINUS_ROOT=/mnt/media/pi-media/containers/terminus`, following the same `containers/<name>/` convention as
the other containers on the Pi:

| Path | Contents |
|---|---|
| `data/postgres.img` → `data/postgres/` | PostgreSQL data, in an ext4 image loop-mounted via `/etc/fstab` |
| `data/valkey/` | Valkey snapshot |
| `data/uploads/` | rendered screens and uploads (`/app/public/uploads`) |
| `log/postgres/` | `postgresql-<weekday>.log`, overwritten after a week |
| `log/valkey/` | `valkey.log` |
| `backups/<timestamp>/` | output of `scripts/backup.sh` |

pi-media is NTFS, and ntfs-3g can't `chmod`/`chown`. PostgreSQL refuses a data directory that it doesn't own with
mode 0700, so it gets its own ext4 filesystem inside `data/postgres.img` (4 GB sparse). If the image isn't mounted
(say the disk was slow at boot), the database container fails and keeps restarting rather than creating an empty
database. It recovers by itself once `/mnt/media/pi-media` and the image are mounted (`sudo mount -a`). Valkey
and the uploads directory work fine on NTFS directly. Everything on pi-media is world-readable (mode 777),
which is why `.env` is not kept there.

Still on the SD card:
- `~/pi-trmnl/.env`: settings and secrets, mode 600, readable only by `pi`.
- `web-fonts` and `certificates` named volumes: caches rebuilt on every start. `certificates` has to be a named
  volume because it's seeded from the image.
- web and worker logs: Terminus only logs to stdout in production, so these logs stay in Docker's log store,
  capped at 3 × 10 MB per container (`docker compose logs`).

## Deploy

From this repo on your Mac:

```bash
rsync -av --exclude .git --exclude .env --exclude backups --exclude .agent-docs ./ pi@pi-desktop:~/pi-trmnl/
```

On the Pi, first time only:

```bash
cd ~/pi-trmnl
./scripts/setup-storage.sh   # needs pi-media mounted; uses sudo for mkfs, /etc/fstab and mount
./scripts/init-env.sh        # check HANAMI_PORT and API_URI in .env afterwards
docker compose up -d
docker compose ps            # web and worker show (healthy) after ~1–2 minutes
```

Then open http://192.168.0.10:2300 and create the first account (the first account registered becomes the admin).

## Update

1. Pick a release from https://github.com/usetrmnl/byos_hanami/releases and read its notes.
2. Back up (below).
3. Set `TERMINUS_VERSION` in `.env` on the Pi (and in `.env.example` here, then commit).
4. Apply it:

```bash
cd ~/pi-trmnl && docker compose pull && docker compose up -d
```

Database migrations run automatically when the `web` container starts. Watchtower on this Pi only updates
labelled containers, so it leaves Terminus alone.

If `docker-compose.yml` changed in the repo, rsync it over first (see Deploy).

## Backup and restore

```bash
cd ~/pi-trmnl && ./scripts/backup.sh
```

This writes `terminus.dump` and `uploads.tar.gz` to `/mnt/media/pi-media/containers/terminus/backups/<timestamp>/`.
They're on the same disk as the live data, so copy them, and `~/pi-trmnl/.env`, somewhere else.

Restore into a running stack:

```bash
cd ~/pi-trmnl && set -a && source .env && set +a
docker compose exec -T database pg_restore -U "$DATABASE_USER" -d "$DATABASE_NAME" --clean --if-exists < "$TERMINUS_ROOT/backups/<timestamp>/terminus.dump"
tar xzf "$TERMINUS_ROOT/backups/<timestamp>/uploads.tar.gz" -C "$TERMINUS_ROOT/data/uploads"
docker compose restart web worker
```

## Troubleshooting

- `docker compose logs -f web worker`; PostgreSQL and Valkey logs are under `$TERMINUS_ROOT/log/`.
- Changing `DATABASE_PASSWORD` or `KEYVALUE_PASSWORD` after first start locks Terminus out of its data;
  keep the original `.env`.
- If the Pi's IP changes, update `API_URI` in `.env` and on the device, then `docker compose up -d`.
- `pg_dump: error: aborting because of server version mismatch` / `structure dumped ... FAILED` in the
  web log at startup is harmless: migrations have already run; only the optional schema dump fails because
  the Terminus image ships a PostgreSQL 18 client against the PostgreSQL 19 server (same as upstream).
  `scripts/backup.sh` runs `pg_dump` inside the database container, so backups are unaffected.
