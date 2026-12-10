# pi-trmnl

Self-hosted [Terminus](https://github.com/usetrmnl/byos_hanami) (TRMNL's "bring your own server") on the
Raspberry Pi `pi-desktop` (192.168.0.10, Pi 4B 4 GB, Debian 12, arm64), for an e-ink display built from an
old Kindle.

| | |
|---|---|
| Web UI / device API | http://192.168.0.10:2300 |
| Deployed at | `~/pi-trmnl` on the Pi |
| Containers | `terminus-web-1`, `terminus-worker-1`, `terminus-database-1` (PostgreSQL), `terminus-keyvalue-1` (Valkey) |
| Data | Docker volumes `terminus_database-data`, `terminus_keyvalue-data`, `terminus_web-uploads`, `terminus_web-fonts` |

PostgreSQL and Valkey are only reachable inside the compose network; nothing but port 2300 is published.
Pi-hole runs on a different host (192.168.0.50) and is not touched by this stack.

## Files

- `compose.yml` – the stack, adapted from upstream's `compose.yml` (pinned version, no DB ports, smaller memory limits).
- `.env.example` – settings template. The real `.env` holds secrets and is git-ignored.
- `scripts/init-env.sh` – creates `.env` with generated secrets (won't overwrite an existing one).
- `scripts/backup.sh` – dumps the database and uploads to `backups/<timestamp>/`.

## Deploy

From this repo on your Mac:

```bash
rsync -av --exclude .git --exclude .env --exclude backups ./ pi@pi-desktop:~/pi-trmnl/
```

On the Pi, first time only:

```bash
cd ~/pi-trmnl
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

If `compose.yml` changed in the repo, rsync it over first (see Deploy).

## Backup and restore

```bash
cd ~/pi-trmnl && ./scripts/backup.sh
```

This writes `backups/<timestamp>/terminus.dump` and `uploads.tar.gz`. Copy them, and `.env`, off the Pi.

Restore into a running stack:

```bash
cd ~/pi-trmnl && set -a && source .env && set +a
docker compose exec -T database pg_restore -U "$DATABASE_USER" -d "$DATABASE_NAME" --clean --if-exists < backups/<timestamp>/terminus.dump
docker run --rm -v terminus_web-uploads:/data -v "$PWD/backups/<timestamp>":/backup alpine tar xzf /backup/uploads.tar.gz -C /data
docker compose restart web worker
```

## Troubleshooting

- `docker compose logs -f web worker`
- Changing `DATABASE_PASSWORD` or `KEYVALUE_PASSWORD` after first start locks Terminus out of its data;
  keep the original `.env`.
- If the Pi's IP changes, update `API_URI` in `.env` and on the device, then `docker compose up -d`.
- `pg_dump: error: aborting because of server version mismatch` / `structure dumped ... FAILED` in the
  web log at startup is harmless: migrations have already run; only the optional schema dump fails because
  the Terminus image ships a PostgreSQL 18 client against the PostgreSQL 19 server (same as upstream).
  `scripts/backup.sh` runs `pg_dump` inside the database container, so backups are unaffected.
