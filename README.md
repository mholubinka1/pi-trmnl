# pi-trmnl

Self-hosted [Terminus](https://github.com/usetrmnl/byos_hanami) (TRMNL's "bring your own server") on the
Raspberry Pi `pi-desktop` (192.168.0.10, Pi 4B 4 GB, Debian 12, arm64), for an e-ink display built from an
old Kindle.

| | |
|---|---|
| Web UI / device API | <http://192.168.0.10:2300> |
| Deployed at | `~/pi-trmnl` on the Pi (deploy files and `.env` only, no git checkout; see [Deploy](#example-pi-desktop-deploy)) |
| Containers | `terminus-server`, `terminus-renderer`, `terminus-postgres`, `terminus-queue`, `terminus-dashboard-feed` (see [Containers](#containers)) |
| Config, data, logs, backups | `/mnt/media/pi-media/containers/terminus/` on the pi-media USB disk (see [Storage layout](#example-pi-desktop-storage-layout)) |
| Dashboard feed config | `/mnt/media/pi-media/containers/terminus-dashboard-feed/config/config.yml` (see [Dashboard feed](#dashboard-feed)) |

New here? Follow [Install](#install) to set the stack up on your own Linux host. The rest of this README
uses the repo owner's Pi as its worked example.

PostgreSQL and Valkey are only reachable inside the compose network; nothing but port 2300 is published.
Pi-hole runs on a different host (192.168.0.50) and is not touched by this stack.

## Containers

| Container | Description |
|---|---|
| `terminus-server` | Runs the Terminus web app on port 2300, serving both the browser UI where you manage devices and screens and the device API the Kindle polls for its next image, and applies database migrations on startup. |
| `terminus-renderer` | Runs Terminus's background jobs with Sidekiq, mainly turning screens into e-ink images with headless Chromium and saving them to the uploads folder on pi-media for the server to hand out. |
| `terminus-postgres` | PostgreSQL database holding all Terminus state (accounts, devices, screens and playlists), with its data in an ext4 disk image loop-mounted from pi-media and reachable only from inside the stack. |
| `terminus-queue` | Valkey (an open-source Redis fork) holding the job queue that the server fills and the renderer works through, plus a short-term cache, saved to a snapshot on pi-media and reachable only from inside the stack. |
| `terminus-dashboard-feed` | Collects trains, trams, buses, line status, disruptions, the weather and bin day for the screen and serves them as `/dashboard.json`, plus `/health`, on port 8080. Reachable only on the stack's network: no port is published. |

## Files

- `docker-compose.yml` – the stack, adapted from upstream's `compose.yml` (pinned version, no DB ports, smaller
  memory limits, data and logs on pi-media). pi-desktop keeps a hand-synced reference copy that is never run (see
  [Deploy](#example-pi-desktop-deploy)).
- `.env.example` – settings template. The real `.env` holds secrets, lives on the SD card at `~/pi-trmnl/.env` (mode 600) and is git-ignored.
- `scripts/setup-storage.sh` – creates the pi-media directory layout and the PostgreSQL and uploads disk images + fstab entries.
- `scripts/init-env.sh` – creates `.env` with generated secrets (won't overwrite an existing one).
- `dashboard-feed/` – the dashboard-feed service (Python source, tests and its `Dockerfile`).
- `config.yml.template` – the keys-only starting point for the feed's `config.yml`; `dashboard-feed setup` builds the rest (see [Dashboard feed](#dashboard-feed)).
- `scripts/smoke-test-image.sh` – runs a built dashboard-feed image through its compose service and checks it (CI and dev
  machines; it needs a checkout, so it is not run on the Pi).
- `scripts/smoke-check.sh` – run on the host after `provision`: checks the feed answers and Terminus re-rendered the
  dashboard screen in the last 2 minutes.
- `scripts/backup.sh` – dumps the database and uploads to `$TERMINUS_ROOT/backups/<timestamp>/`.

## Install

These steps take a fresh clone to a running stack on any Linux host. Values in `<angle brackets>` and the example
paths are yours to choose. Everything is run from the root of the checkout unless it says otherwise.

1. Prerequisites: a Linux host (arm64 or amd64) with Docker Engine and the Compose v2 plugin (`docker compose`),
   git and openssl (`scripts/init-env.sh` uses it). [uv](https://docs.astral.sh/uv/) is optional: it runs Setup
   from the checkout.
2. Clone the repo onto the host:

   ```bash
   git clone <this repo's URL> pi-trmnl && cd pi-trmnl
   ```

3. Get two keys:
   - a TfL Unified API app key from <https://api-portal.tfl.gov.uk>;
   - a Rail Data Marketplace Live Departure Board *consumer key* from <https://raildata.org.uk> (the consumer secret
     is not used).
4. Create `.env` with generated secrets (mode 600), then edit it:

   ```bash
   ./scripts/init-env.sh
   ```

   Set these to suit your host:
   - `TERMINUS_ROOT`: the folder for Terminus's data and logs, for example `/srv/terminus`.
   - `DASHBOARD_FEED_ROOT`: the folder for the feed's config, for example `/srv/terminus-dashboard-feed`.
   - `DOCKERHUB_USERNAME`: your own Docker Hub name, or any name if you only build the image locally.
   - `HANAMI_PORT`: the port for the web UI and device API.
   - `API_URI`: `http://<your host's IP>:<HANAMI_PORT>`.

   Do not change `DATABASE_PASSWORD` or `KEYVALUE_PASSWORD` after the first start: the data folders keep the old
   ones.
5. Create the storage folders and give each container's user the folders it writes to:

   This step's first line loads `.env` into the shell, and steps 6 and 7 use it too: run it again in any new terminal.

   ```bash
   set -a && . ./.env && set +a
   sudo mkdir -p "$TERMINUS_ROOT"/data/{postgres,valkey,uploads} "$TERMINUS_ROOT"/log/{postgres,valkey} \
     "$TERMINUS_ROOT/backups" "$DASHBOARD_FEED_ROOT/config"
   sudo chown "$(id -u):$(id -g)" "$TERMINUS_ROOT/backups" "$DASHBOARD_FEED_ROOT/config"
   sudo chown 1000:1000 "$TERMINUS_ROOT/data/uploads"
   sudo chown 70 "$TERMINUS_ROOT/log/postgres"
   sudo chown 999 "$TERMINUS_ROOT/log/valkey"
   ```

   Terminus runs as uid 1000, PostgreSQL as uid 70 and Valkey as uid 999 in the pinned images. Each takes over its
   data folder on start, but not its log folder. You own `backups` and the config folder, so Setup and `cp`
   write there without sudo. The feed reads `config.yml` as uid 1000, so it must stay readable by all:
   `cp` gives it mode 644 under the usual umask, and Setup keeps the mode it finds (`chmod 644` it if not).
   `scripts/setup-storage.sh` is not for this: it builds the pi-desktop and pi-media layout (NTFS with loop-mounted
   images) and refuses to run unless pi-media is mounted.
   What the stack mounts:

   | Source | Holds | Set by |
   |---|---|---|
   | `$TERMINUS_ROOT/data/postgres` | PostgreSQL data | `TERMINUS_ROOT` |
   | `$TERMINUS_ROOT/log/postgres` | PostgreSQL logs | `TERMINUS_ROOT` |
   | `$TERMINUS_ROOT/data/valkey` | Valkey snapshot | `TERMINUS_ROOT` |
   | `$TERMINUS_ROOT/log/valkey` | Valkey log | `TERMINUS_ROOT` |
   | `$TERMINUS_ROOT/data/uploads` | rendered screens and uploads | `TERMINUS_ROOT` |
   | `$DASHBOARD_FEED_ROOT/config` | `config.yml`, mounted read-only at `/config` | `DASHBOARD_FEED_ROOT` |
   | `web-fonts` | font cache, a named volume | none: Docker manages it |

   `$TERMINUS_ROOT/backups` is for backups. `scripts/backup.sh` needs the pi-desktop layout (it refuses to run unless
   `data/uploads` is a mount point), so on another host back up by hand, once the stack is running (step 8):

   ```bash
   set -a && . ./.env && set +a
   dest="$TERMINUS_ROOT/backups/$(date +%Y%m%d-%H%M%S)" && mkdir -p "$dest" &&
     docker compose exec -T database pg_dump -U "$DATABASE_USER" -d "$DATABASE_NAME" --format=custom \
     > "$dest/terminus.dump" &&
     sudo tar czf "$dest/uploads.tar.gz" -C "$TERMINUS_ROOT/data/uploads" . &&
     cp "$DASHBOARD_FEED_ROOT/config/config.yml" "$dest/"
   ```

   Restore as in [Backup and restore](#backup-and-restore), from your checkout rather than `~/pi-trmnl`.
6. Build the dashboard-feed image on the host, under the name compose looks for, so it needs no pull:

   ```bash
   docker build -t "docker.io/$DOCKERHUB_USERNAME/pi-trmnl-dashboard-feed:latest" dashboard-feed
   ```

   `docker compose pull` would then fail for dashboard-feed unless you push the image to your own Docker Hub
   account. Leave `DASHBOARD_FEED_VERSION` at `latest` in `.env`, or tag the build with its value instead. To update
   the feed, pull the repo and rebuild.
7. Build `config.yml`: copy the template, put both keys in it, then run Setup (see
   [Set up config.yml](#set-up-configyml) for what it asks). Either from the checkout:

   ```bash
   cp config.yml.template config.yml
   # edit config.yml: tfl.app_key and rail.api_key
   (cd dashboard-feed && uv run dashboard-feed setup --config-file ../config.yml)
   ```

   or in the image, with the filled-in file copied into the config folder first:

   ```bash
   cp config.yml.template "$DASHBOARD_FEED_ROOT/config/config.yml"
   # edit that file: tfl.app_key and rail.api_key
   docker run --rm -it --user "$(id -u):$(id -g)" -v "$DASHBOARD_FEED_ROOT/config:/config" \
     "docker.io/$DOCKERHUB_USERNAME/pi-trmnl-dashboard-feed:latest" setup --config-file /config/config.yml
   ```

   If you ran Setup from the checkout, put the result where the stack reads it:

   ```bash
   cp config.yml "$DASHBOARD_FEED_ROOT/config/config.yml"
   ```

8. Start the stack and check it:

   ```bash
   docker compose up -d
   docker compose ps   # wait until web, worker and dashboard-feed show (healthy)
   docker compose exec web curl -fsS http://dashboard-feed:8080/dashboard.json
   ```

   Then open `http://<your host's IP>:<HANAMI_PORT>` and register the first account (it becomes the admin).
9. Put the dashboard on the Kindle: follow [Show the dashboard on the Kindle](#show-the-dashboard-on-the-kindle).

## Example: pi-desktop storage layout

This is the repo owner's setup on one Raspberry Pi; on any other host follow [Install](#install) instead.

Nothing but the deploy files and `.env` in `~/pi-trmnl` and a small font cache is on the SD card. Everything else is under
`TERMINUS_ROOT=/mnt/media/pi-media/containers/terminus`, except the feed's config (below), following the same
`containers/<name>/` convention as the other containers on the Pi:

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

The feed has its own folder, following the same `containers/<container name>/config` convention:
`/mnt/media/pi-media/containers/terminus-dashboard-feed/config/config.yml` (`DASHBOARD_FEED_ROOT` in `.env`).
That is the only file there. It is mounted read-only at `/config`. Like everything on pi-media it is
world-readable, so any process on the Pi can read the API keys in it. That risk is accepted.

Still on the SD card:

- `~/pi-trmnl/.env`: settings and secrets, mode 600, readable only by `pi`.
- `web-fonts` named volume: a font cache downloaded again on every start.
- web and worker logs: Terminus only logs to stdout in production, so these logs stay in Docker's log store,
  capped at 3 × 10 MB per container (`docker compose logs`).

## Example: pi-desktop deploy

This is the repo owner's setup on one Raspberry Pi; on any other host follow [Install](#install) instead.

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

On the Pi, first time only, after copying the deploy files over (above):

1. `cd ~/pi-trmnl && ./scripts/setup-storage.sh` (needs pi-media mounted; uses sudo for mkfs, /etc/fstab and mount).
   It also creates the feed's config folder.
2. `./scripts/init-env.sh`, then edit `.env`: check `HANAMI_PORT` and `API_URI`, and replace the `DOCKERHUB_USERNAME`
   placeholder with the real account (otherwise the pull fails and nothing starts).
3. On your Mac, build `config.yml` in your checkout: fill in the keys from `config.yml.template` and run setup (see
   [Set up config.yml](#set-up-configyml)). Then copy it over from there: `scp config.yml pi@pi-desktop:/mnt/media/pi-media/containers/terminus-dashboard-feed/config/`.
   Without it the feed exits and keeps restarting.
4. `docker compose up -d`
5. Wait until `docker compose ps` shows web, worker and dashboard-feed as (healthy), after about 1–2 minutes, then
   check the feed from inside the stack: `docker compose exec web curl -fsS http://dashboard-feed:8080/dashboard.json`

To add the feed to a Pi that already runs Terminus (`init-env.sh` won't touch an existing `.env`, and Compose refuses
to start any service until `DASHBOARD_FEED_ROOT` and `DOCKERHUB_USERNAME` are set in it):

1. Copy the deploy files over (above), so the Pi has the new `docker-compose.yml`, `.env.example` and `scripts/`.
2. Append `DASHBOARD_FEED_ROOT`, `DOCKERHUB_USERNAME` and `DASHBOARD_FEED_VERSION` from `.env.example` to
   `~/pi-trmnl/.env`, and set `DOCKERHUB_USERNAME` to the real account.
3. Run `./scripts/setup-storage.sh`. It creates the config folder.
4. Copy `config.yml` over from your Mac, as in the first-time step 3 above.
5. `docker compose pull dashboard-feed && docker compose up -d`
6. Once `docker compose ps` shows dashboard-feed as (healthy), check it:
   `docker compose exec web curl -fsS http://dashboard-feed:8080/dashboard.json`

Then open <http://192.168.0.10:2300> and create the first account (the first account registered becomes the admin),
and follow [Show the dashboard on the Kindle](#show-the-dashboard-on-the-kindle).

## Show the dashboard on the Kindle

This needs a running stack and a Terminus account. The Kindle must be jailbroken with KOReader installed (see the
plugin's own README for that).

1. Connect the Kindle to Terminus with the [TRMNL KOReader plugin](https://github.com/usetrmnl/trmnl-koreader):
   - In Terminus, add the Kindle under **Devices** with its MAC address (KOReader shows it under **Menu → Network →
     Info**), as model `amazon_kindle_paperwhite_7th_gen`, and give it a label. Copy its API key. Provision later
     moves it to a landscape model of its own.
   - Put the key in the plugin's `trmnl.koplugin/apikey.txt`, copy the `trmnl.koplugin` folder to
     `/koreader/plugins/` on the Kindle over USB, and restart KOReader.
   - In **Tools → TRMNL Display → Configure TRMNL**, set **Base URL** to your `API_URI`, for example
     `http://192.168.0.10:2300`.
   - Turn on **Tools → More tools → Keep alive**, turn off **Settings → Device → Auto suspend timeout**, then choose
     **Tools → TRMNL Display → Start dashboard**.
2. Fill in the `terminus` block of `config.yml` (see [Set up config.yml](#set-up-configyml)): your Terminus login and
   the Kindle's label. Copy the file to `$DASHBOARD_FEED_ROOT/config/config.yml` again if you edited it elsewhere.
3. Run provision from the deploy folder:

   ```bash
   docker compose run --rm dashboard-feed provision
   ```

   It creates a `pi_trmnl_kindle_landscape` model, a copy of the Kindle's that lays the page out sideways, and moves
   the Kindle to it. Hold the Kindle in landscape to read the screen. Then it creates the "dashboard" extension, which
   fetches the feed every minute and renders the screen for that model, and waits up to 2 minutes for its first
   render. Then it puts that screen in a "Home" playlist, assigns Home to the Kindle, sets the Kindle's refresh rate
   from `schedule` and clears any sleep window it has. It is safe to run again: it updates what is there and
   creates nothing twice. Run it again after changing `schedule` or updating the feed image, which carries the
   screen's template. It stops with one line naming the problem if Terminus can't be reached, refuses the login, or
   has no device with that label.
4. Check it:

   ```bash
   ./scripts/smoke-check.sh
   ```

   It checks that the feed answers and that the screen was rendered in the last 2 minutes, and says when after the
   minute the render finished. Within a minute or two the Kindle shows the dashboard.

The screen's fonts, British Rail Light and Dark (Rail Alphabet look-alikes) and Railway (a Johnston look-alike), are
served to Terminus by the feed at `/fonts/`, through the stylesheet `/fonts/screen.css`. Their sources and licences are in
`dashboard-feed/src/dashboard_feed/fonts/NOTICE.md`, and ADR 0003 explains the choice.

## Update

1. Pick a release from <https://github.com/usetrmnl/byos_hanami/releases> and read its notes.
2. Back up (below).
3. Set `TERMINUS_VERSION` in `.env` on the Pi (and in `.env.example` here, then merge it to main).
4. Apply it:

```bash
cd ~/pi-trmnl && docker compose pull && docker compose up -d
```

If you built the feed image yourself ([Install](#install) step 6), run `docker compose pull --ignore-pull-failures`
instead, from your checkout, so the failed feed pull does not stop the rest.

Database migrations run automatically when the `web` container starts. Watchtower on this Pi only updates
labelled containers, so it leaves Terminus alone.

If any deploy file changed in the repo, copy the changed deploy files over with scp first (see
[Deploy](#example-pi-desktop-deploy)). If
`docker-compose.yml` changed, update pi-desktop's reference copy too.

The feed follows the `latest` tag by default. A `config.yml` whose `weather` block still gives `latitude` and
`longitude` must have them replaced with `postcode` first, or the new image will keep restarting. To update it:

```bash
cd ~/pi-trmnl && docker compose pull dashboard-feed && docker compose up -d dashboard-feed
```

If you built the image yourself ([Install](#install) step 6), pull the repo, rebuild, then
`docker compose up -d dashboard-feed` instead.

To pin a build, set `DASHBOARD_FEED_VERSION` in `.env` to the full SHA of a commit on main that has a tag on Docker Hub.
`Publish Image` tags the commit it builds, but a commit merged while another publish is still waiting can be skipped.

## Dashboard feed

`terminus-dashboard-feed` builds the screen's data and serves it to Terminus. Terminus reaches it at
`http://dashboard-feed:8080/dashboard.json`.

A tram stop's times come from TfL's Unified API or, while that has none for the stop or fails, from TfL's Countdown feed,
which needs no key. "No arrivals" means both answered and neither has a tram.

For tram stops and London Overground stations it also asks TfL for line status, today and the next 14 days, at most
every 15 minutes. An Overground station's TfL stop and lines are looked up by its name, once an Overground train is on
its card or while the card has no trains.
For National Rail stations, two optional keys (see [Set up config.yml](#set-up-configyml)) add the railway's own
disruption news. `rail.disruptions_api_key` adds unplanned disruption at each station now, shown as "Disruption".
`rail.kb_api_key` adds planned work in the next 14 days, matched to each station by name and by where its trains go,
and shown as "Engineering works" while it is under way at the station. Planned work is matched from free text, so some
is missed and some is wrong. Each feed is called at most every 15 minutes.

With the optional `bins` block, the header shows the next bin day under the date, for example "Next Collections: Tue 29
Dec – Paper, Refuse, Food", or "Today" or "Tomorrow" in place of the date. It comes from
[bromley-bin-reminder](https://github.com/mholubinka1/bromley-bin-reminder), asked at most once an hour, or every 10
minutes while it is failing. While it cannot be reached, the last bin day known stays until its date passes. For up to a
day after a collection, the next one can be missing a bin, until the bin reminder reads the council's page again.

In `dashboard.json`, each rail and tram entry's `line_status` is the status under way (or null), and `disruptions`
lists each one's next disruption with its first and last days and a summary from TfL or National Rail.

### Set up config.yml

Copy `config.yml.template` to `config.yml` at the root of your checkout (it is git-ignored) and fill in the two
keys. Then run `uv run dashboard-feed setup` in `dashboard-feed/`, in a terminal. Setup:

1. Asks for your home postcode and checks it on postcodes.io.
2. Downloads NaPTAN's rail stations (about 27 MB) and lists the active ones within 1.5 km, nearest first. Move with
   ↑/↓ and press Enter to add one, or pick **Done** to finish. Added stations leave the list, and it stops at 4.
3. For each station, shows its live departure board's destinations for direction A. Tick them with Space and press
   Enter. Tick **Type station names instead** to add stations by name as well, or tick nothing to type them all. If
   a name matches several stations, pick one from the list or pick **None of these** and type again. Then it does the
   same for direction B, leaving out A's destinations. Tick **No direction B** for a station you only travel from one
   way, or leave B's names blank when there is no list. Last, it asks for each direction's label.
4. Asks TfL for the bus and tram stops within 1 km and lists them nearest first, with each one's name, stop letter,
   direction, routes and distance. Type a route number or part of a name to narrow the list, press Enter to add a
   stop, and pick **Done** to finish. It stops at 6. Outside London there are none. If TfL fails, setup says why and
   still writes the rail stations.
5. Rewrites `config.yml` with the keys kept, the stations, the stops, the default schedule, a 5-day forecast and
   `Europe/London`, copying the previous file to `config.yml.bak` (also git-ignored).

Setup needs an interactive terminal: it stops before asking anything if it isn't in one. To add stops or stations by
hand (see [Find stop and station ids](#find-stop-and-station-ids)), use this shape:

```yaml
boards:
    - name: Example Junction
      crs: AAA
      directions:
          - label: Northbound
            destinations: [BBB, CCC]
          - label: Southbound
            destinations: [DDD]
    - name: Example Terminus
      crs: EEE
      directions:
          - label: To town
            destinations: [AAA]
bus_stops:
    - naptan_id: 490000000000A
    - naptan_id: 940GZZEXAMPL
```

Nothing is written if you cancel
with Ctrl-C or a service fails. Copy the result to `$DASHBOARD_FEED_ROOT/config/config.yml` on the host (see
[Install](#install) step 7). The file holds:

- `tfl.app_key`: your TfL Unified API key.
- `rail.api_key`: the Rail Data Marketplace Live Departure Board *consumer key*. The consumer secret is not used.
- `rail.disruptions_api_key` and `rail.kb_api_key`: both optional. Each is the *consumer key* of its own Rail Data
  Marketplace subscription: **National Rail Disruptions** for the first, which adds unplanned disruption, and
  **Knowledgebase Incidents data feed** for the second, which adds planned work. Setup keeps them. An older image
  refuses these keys, so pull the new image before adding them.
- `schedule`: `refresh_seconds`, how often the Kindle asks for the screen. A config from before the sleep window was
  removed also has `sleep_start` and `sleep_end`. The new image refuses to start with them and an older one refuses to
  start without them, so pull the new image, then delete both before starting it.
- `boards`: rail stations in screen order, each with one or two directions and the destination CRS codes for each.
- `bus_stops`: bus and tram stops as NaPTAN ids, in screen order.
- `weather`: your home `postcode` and `days` (1 to 7) of forecast to show. The block is required. The postcode is
  stored upper case with one space, and is never logged. The feed looks it up on postcodes.io (no key) at its first
  weather refresh, retrying every 10 minutes until it succeeds, and sends Open-Meteo's forecast and air-quality APIs
  (no key) the location to 2 decimal places only. Both are fetched at most every 10 minutes. Under the current
  weather, the screen's header shows today's highest UV index, the European air quality band (A/Q) and the
  highest pollen level (P/C) with its type (no pollen when there is none; the type is left out when the bins need the
  room). Air quality and pollen are left out while their call fails; the
  forecast is not affected. A `weather` block that still gives `latitude` and `longitude` is refused: replace them
  with `postcode` **before** pulling a new image, or the container will keep restarting.
- `terminus`: optional, and read only by `provision`. It holds `url` (default `http://web:2300`, Terminus inside the
  stack), the `email` and `password` you log in to Terminus with, and `device`, the Kindle's label in Terminus. Setup
  keeps the block as it finds it, and refuses to run if a field is wrong.
- `bins`: optional. Its `url` is the bin reminder's `/collections.json`, for example
  `http://<host>:8090/collections.json`, an http(s) address with no user or password. Setup keeps the block as it finds
  it, and refuses to run if the address is wrong. An older image refuses the block, so pull the new image before adding
  it.

The screen holds 8 cards and 5 bus stops. Each rail direction is one card and each tram stop is one. The feed refuses
to start, and setup stops offering, anything past that.

A bad field makes the container exit with a message that names it, and Docker keeps restarting it until the file is
fixed (`docker compose logs dashboard-feed`). The file is read
at start, so run `docker compose restart dashboard-feed` after editing it.

### Find stop and station ids

Neither command needs a config file or keys:

- `find-stop "<name>"` lists bus and tram stops with letter, direction, routes and NaPTAN id.
- `find-station "<name>"` prints the CRS code. It downloads about 27 MB of NaPTAN data on every call.

On the Pi, run `docker compose run --rm --no-deps dashboard-feed find-stop "<name>"`. On a dev machine, run
`uv run dashboard-feed find-stop "<name>"` in `dashboard-feed/`.

### Commands

`serve` is the default. It takes `--port` (default 8080) and `--config-file` (default `/config/config.yml`). Compose runs it
on 8080. To use another port, give the service `command: [serve, --port, <port>]` and change its healthcheck URL to match.

`provision` takes `--config-file` (default `/config/config.yml`). Run it in the stack with
`docker compose run --rm dashboard-feed provision` (see [Show the dashboard on the Kindle](#show-the-dashboard-on-the-kindle)).

`setup` takes `--config-file` (default `config.yml` at the checkout's root). It runs from a checkout, as above, or in
the image with a terminal attached: `docker run --rm -it --user <uid>:<gid> -v <config folder>:/config <image> setup
--config-file /config/config.yml`. The folder must be writable by that user (uid 1000, the container's own, if you leave
`--user` out), since setup writes `config.yml.bak` beside the file.

## Backup and restore

```bash
cd ~/pi-trmnl && ./scripts/backup.sh
```

This writes `terminus.dump` and `uploads.tar.gz` to `/mnt/media/pi-media/containers/terminus/backups/<timestamp>/`.
They're on the same disk as the live data, so copy them, and `~/pi-trmnl/.env`, somewhere else. The script doesn't
back up the feed's `config.yml`: keep a copy of `$DASHBOARD_FEED_ROOT/config/config.yml` (here, the one in your
checkout).

Restore into a running stack:

```bash
cd ~/pi-trmnl && set -a && source .env && set +a
docker compose exec -T database pg_restore -U "$DATABASE_USER" -d "$DATABASE_NAME" --clean --if-exists < "$TERMINUS_ROOT/backups/<timestamp>/terminus.dump"
sudo tar xzf "$TERMINUS_ROOT/backups/<timestamp>/uploads.tar.gz" -C "$TERMINUS_ROOT/data/uploads"
docker compose restart web worker
```

## Developing

The dashboard-feed service lives in `dashboard-feed/`, managed with uv. Its Python is pinned in
`dashboard-feed/.python-version`, which uv, CI and the PR title check all read. A test fails when the pin differs
from the Dockerfile's `python` image, so a Dependabot bump of that image needs the pin moved with it. To set up a
new machine:

```bash
cd dashboard-feed && uv sync && uv run pre-commit install --install-hooks
```

When the pin moves, run `uv run pre-commit clean` once: pre-commit keeps each hook's environment on the Python it
was built with, and black then fails its safety check on code formatted for the newer one.

That installs the pre-commit and commit-msg hooks from `.pre-commit-config.yaml`: formatting, lint, types, security,
spelling, gitleaks (plus a rule for config keys in `.gitleaks.toml`) and the tests. Commit messages follow
[Conventional Commits](https://www.conventionalcommits.org/), and so do PR titles: `main` takes squash merges
titled after the PR, and the `Check PR Title` job checks them against the same hook. Run every hook by hand with
`uv run pre-commit run --all-files`.

CI has two workflows. `.github/workflows/ci.yml` ("CI") runs on every pull request, push to main and manual dispatch,
with five jobs grouped by kind of failure:

- `Lint, Scan and Validate` runs first and is the fast gate: the pre-commit hooks except pytest, gitleaks over the git
  history and `docker compose config` against `.env.example`.
- `Run Tests` (pytest except the browser tests, failing under 80% coverage), `Render Template` and `Build Image` run in
  parallel once the gate passes.
- `Render Template` renders the Kindle screen (`dashboard-feed/src/dashboard_feed/templates/dashboard.liquid`) from
  the fixtures in `dashboard-feed/tests/fixtures/dashboard/` in Chromium at 1448x1072, in 16 greys, with the screen's
  fonts served from the package and DejaVu Sans for the header and weather. It runs the browser tests and fails on a
  Liquid error, on a screen font that does not load, or on anything that overflows its place. The pictures are attached to the run as
  the `dashboard-screens` artifact.
- `Build Image` logs in to Docker Hub, builds the dashboard-feed image on arm64, runs `scripts/smoke-test-image.sh`
  against it and runs Trivy, which fails on any fixable HIGH or CRITICAL vulnerability. The login and the image pulls
  retry up to 3 times, so a registry glitch never re-runs the tests; the build and the scan run once. Without the
  Docker Hub secrets, as on a fork's or Dependabot's pull request, it notes this and pulls anonymously.
- `Publish Image` runs on main for pushes and manual dispatch, after the other jobs pass, and pushes
  `docker.io/<user>/pi-trmnl-dashboard-feed` as `:<sha>` and `:latest`.

`Build Image` and `Publish Image` read the repo secrets `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` (a Docker Hub access
token with read and write access); no other job does. `Build Image` runs on pull requests, so a branch pushed to this repo
can read the write token through its own copy of `ci.yml`; forks and Dependabot get no secrets. Anyone given push access
should be trusted with it, or `Build Image` should get a separate read-only token.

`.github/workflows/pr-title.yml` ("PR Title") runs `Check PR Title` on pull requests, and re-runs when the title is
edited without re-running CI.

`main` must be protected by hand in the repo settings: a pull request is required, and `Lint, Scan and Validate`,
`Run Tests`, `Render Template`, `Build Image` and `Check PR Title` must pass.

The smoke test runs anywhere with Docker. Build the image first, then run the script:

```bash
docker build -t docker.io/<user>/pi-trmnl-dashboard-feed:dev dashboard-feed
scripts/smoke-test-image.sh docker.io/<user>/pi-trmnl-dashboard-feed:dev
```

Stop any running dashboard-feed first: the service has a fixed container name.

To see the screen locally, install Chromium once, then render any fixture to a PNG:

```bash
cd dashboard-feed && uv run playwright install chromium
uv run python tools/screen.py --out /tmp/screens tests/fixtures/dashboard/normal.json
```

The rail and TfL fonts come from the package. Without DejaVu Sans installed, Chromium sets the header and weather in
another font, so `Render Template` in CI is the reference for what fits.

## Troubleshooting

- `docker compose logs -f web worker`; PostgreSQL and Valkey logs are under `$TERMINUS_ROOT/log/`.
- Changing `DATABASE_PASSWORD` or `KEYVALUE_PASSWORD` after first start locks Terminus out of its data;
  keep the original `.env`.
- If the Pi's IP changes, update `API_URI` in `.env` and on the device, then `docker compose up -d`.
- `pg_dump: error: aborting because of server version mismatch` / `structure dumped ... FAILED` in the
  web log at startup is harmless: migrations have already run; only the optional schema dump fails because
  the Terminus image ships a PostgreSQL 18 client against the PostgreSQL 19 server (same as upstream).
  `scripts/backup.sh` runs `pg_dump` inside the database container, so backups are unaffected.
