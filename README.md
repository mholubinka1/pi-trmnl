# pi-trmnl

Self-hosted [Terminus](https://github.com/usetrmnl/byos_hanami) (TRMNL's "bring your own server") on the
Raspberry Pi `pi-desktop` (192.168.0.10, Pi 4B 4 GB, Debian 12, arm64), for an e-ink display built from an
old Kindle.

| | |
|---|---|
| Web UI / device API | <http://192.168.0.10:2300> |
| Deployed at | `~/pi-trmnl` on the Pi (deploy files and `.env` only, no git checkout; see [Deploy](#deploy)) |
| Containers | `terminus-server`, `terminus-renderer`, `terminus-postgres`, `terminus-queue` (see [Containers](#containers)) |
| Config, data, logs, backups | `/mnt/media/pi-media/containers/terminus/` on the pi-media USB disk (see [Storage layout](#storage-layout)) |

PostgreSQL and Valkey are only reachable inside the compose network; nothing but port 2300 is published.
Pi-hole runs on a different host (192.168.0.50) and is not touched by this stack.

## Containers

| Container | Description |
|---|---|
| `terminus-server` | Runs the Terminus web app on port 2300, serving both the browser UI where you manage devices and screens and the device API the Kindle polls for its next image, and applies database migrations on startup. |
| `terminus-renderer` | Runs Terminus's background jobs with Sidekiq, mainly turning screens into e-ink images with headless Chromium and saving them to the uploads folder on pi-media for the server to hand out. |
| `terminus-postgres` | PostgreSQL database holding all Terminus state (accounts, devices, screens and playlists), with its data in an ext4 disk image loop-mounted from pi-media and reachable only from inside the stack. |
| `terminus-queue` | Valkey (an open-source Redis fork) holding the job queue that the server fills and the renderer works through, plus a short-term cache, saved to a snapshot on pi-media and reachable only from inside the stack. |

## Files

- `docker-compose.yml` – the stack, adapted from upstream's `compose.yml` (pinned version, no DB ports, smaller
  memory limits, data and logs on pi-media). pi-desktop keeps a hand-synced reference copy that is never run (see
  [Deploy](#deploy)).
- `.env.example` – settings template. The real `.env` holds secrets, lives on the SD card at `~/pi-trmnl/.env` (mode 600) and is git-ignored.
- `scripts/setup-storage.sh` – creates the pi-media directory layout and the PostgreSQL and uploads disk images + fstab entries.
- `scripts/init-env.sh` – creates `.env` with generated secrets (won't overwrite an existing one).
- `scripts/backup.sh` – dumps the database and uploads to `$TERMINUS_ROOT/backups/<timestamp>/`.

## Storage layout

Nothing but the deploy files and `.env` in `~/pi-trmnl` and a small font cache is on the SD card. Everything else is under
`TERMINUS_ROOT=/mnt/media/pi-media/containers/terminus`, following the same `containers/<name>/` convention as
the other containers on the Pi:

| Path | Contents |
|---|---|
| `data/postgres.img` → `data/postgres/` | PostgreSQL data, in an ext4 image loop-mounted via `/etc/fstab` |
| `data/valkey/` | Valkey snapshot |
| `data/uploads.img` → `data/uploads/` | rendered screens and uploads (`/app/public/uploads`), in an ext4 image loop-mounted via `/etc/fstab` |
| `log/postgres/` | `postgresql-<weekday>.log`, overwritten after a week |
| `log/valkey/` | `valkey.log` |
| `backups/<timestamp>/` | output of `scripts/backup.sh` |

pi-media is NTFS, and ntfs-3g can't `chmod`/`chown`. PostgreSQL refuses a data directory that it doesn't own with
mode 0700, so it gets its own ext4 filesystem inside `data/postgres.img` (4 GB sparse). If the image isn't mounted
(say the disk was slow at boot), the database container fails and keeps restarting rather than creating an empty
database. It recovers by itself once `/mnt/media/pi-media` and the image are mounted (`sudo mount -a`).

Uploads need the same treatment: Terminus runs as uid 1000 and chmods every image it saves, which fails with
`EPERM` on NTFS (every file there is owned by root), so `/api/display` returns 500. They get their own ext4
filesystem inside `data/uploads.img` (1 GB sparse), owned by 1000:1000. Both fstab entries use
`x-systemd.requires-mounts-for=/mnt/media/pi-media`, so they mount only after pi-media. If the uploads image
isn't mounted, Terminus writes to the bare NTFS directory and `/api/display` returns 500 again; `sudo mount -a`
followed by `docker compose up -d --force-recreate web worker` recovers it.
`setup-storage.sh` takes the image sizes from `IMAGE_SIZE` (PostgreSQL, default `4G`) and `UPLOADS_IMAGE_SIZE`
(uploads, default `1G`). Nothing prunes old uploads; if `data/uploads` fills up, uploads fail again (with
`ENOSPC`), so grow the image in place (the loop device must be told about the new size before `resize2fs`):

```bash
TERMINUS_ROOT=/mnt/media/pi-media/containers/terminus
dev=$(findmnt -n -o SOURCE "$TERMINUS_ROOT/data/uploads")
# +1G only ever grows the file; a plain size smaller than the image would cut off the filesystem.
sudo truncate -s +1G "$TERMINUS_ROOT/data/uploads.img" && sudo losetup -c "$dev" && sudo resize2fs "$dev"
```

Valkey works fine on NTFS directly. Everything on pi-media is world-readable (mode 777), which is why `.env`
is not kept there.

Still on the SD card:

- `~/pi-trmnl/.env`: settings and secrets, mode 600, readable only by `pi`.
- `web-fonts` named volume: a font cache downloaded again on every start.
- web and worker logs: Terminus only logs to stdout in production, so these logs stay in Docker's log store,
  capped at 3 × 10 MB per container (`docker compose logs`).

## Deploy

The Pi holds only the deploy files: `docker-compose.yml`, `.env.example` and `scripts/`. There's no git checkout
there. Copy them from your Mac once they match `origin/main` exactly. This never touches the Pi's `.env`:

```bash
ssh pi@pi-desktop 'mkdir -p ~/pi-trmnl'   # first time only; quoted so ~ expands on the Pi
git fetch &&
  test -z "$(git diff origin/main -- docker-compose.yml .env.example scripts)" &&
  test -z "$(git status --short --ignored scripts)" &&
  scp -p docker-compose.yml .env.example pi@pi-desktop:~/pi-trmnl/ &&
  scp -rp scripts pi@pi-desktop:~/pi-trmnl/ &&
  echo "Deploy files copied"
```

scp copies your working tree, not a commit. The two `test -z` checks stop the copy if anything isn't on
`origin/main`: local edits, unpushed commits, or ignored files such as `.DS_Store`. If `Deploy files copied`
isn't printed, run `git diff origin/main -- docker-compose.yml .env.example scripts` and
`git status --short --ignored scripts` to see why. `-p` keeps the scripts executable. scp never deletes, so if
a script is removed or renamed here, delete the old copy from `~/pi-trmnl/scripts` by hand.

This repo's `docker-compose.yml` is the source of truth. pi-desktop keeps a reference copy at
`docker/terminus/docker-compose.yml` for its inventory of the Pi's services. Copy any compose change there by hand.
That copy is never run: the containers belong to the compose project in `~/pi-trmnl`.

On the Pi, first time only:

```bash
cd ~/pi-trmnl
./scripts/setup-storage.sh   # needs pi-media mounted; uses sudo for mkfs, /etc/fstab and mount
./scripts/init-env.sh        # check HANAMI_PORT and API_URI in .env afterwards
docker compose up -d
docker compose ps            # web and worker show (healthy) after ~1–2 minutes
```

Then open <http://192.168.0.10:2300> and create the first account (the first account registered becomes the admin).

## Update

1. Pick a release from <https://github.com/usetrmnl/byos_hanami/releases> and read its notes.
2. Back up (below).
3. Set `TERMINUS_VERSION` in `.env` on the Pi (and in `.env.example` here, then merge it to main).
4. Apply it:

```bash
cd ~/pi-trmnl && docker compose pull && docker compose up -d
```

Database migrations run automatically when the `web` container starts. Watchtower on this Pi only updates
labelled containers, so it leaves Terminus alone.

If any deploy file changed in the repo, copy the changed deploy files over with scp first (see Deploy). If
`docker-compose.yml` changed, update pi-desktop's reference copy too.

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

## Developing

The dashboard-feed service lives in `dashboard-feed/` (Python 3.13, managed with uv). To set up a new machine:

```bash
cd dashboard-feed && uv sync && uv run pre-commit install --install-hooks
```

That installs the pre-commit and commit-msg hooks from `.pre-commit-config.yaml`: formatting, lint, types, security,
spelling, gitleaks (plus a rule for config keys in `.gitleaks.toml`) and the tests. Commit messages follow
[Conventional Commits](https://www.conventionalcommits.org/), and so do PR titles: `main` takes squash merges
titled after the PR, and CI's `pr-title` job checks them against the same hook. Run every hook by hand with
`uv run pre-commit run --all-files`.

CI (`.github/workflows/checks.yml`) runs `lint` (the same hooks, plus gitleaks over the git history), `test` (pytest, failing under 80% coverage) and
`compose` (`docker compose config` against `.env.example`) on every pull request and push to main, plus
`pr-title` on pull requests only. `main` must be protected by hand in the repo settings: a pull request is
required, and `lint`, `test`, `compose` and `pr-title` must pass.

## Troubleshooting

- `docker compose logs -f web worker`; PostgreSQL and Valkey logs are under `$TERMINUS_ROOT/log/`.
- Changing `DATABASE_PASSWORD` or `KEYVALUE_PASSWORD` after first start locks Terminus out of its data;
  keep the original `.env`.
- If the Pi's IP changes, update `API_URI` in `.env` and on the device, then `docker compose up -d`.
- `pg_dump: error: aborting because of server version mismatch` / `structure dumped ... FAILED` in the
  web log at startup is harmless: migrations have already run; only the optional schema dump fails because
  the Terminus image ships a PostgreSQL 18 client against the PostgreSQL 19 server (same as upstream).
  `scripts/backup.sh` runs `pg_dump` inside the database container, so backups are unaffected.
