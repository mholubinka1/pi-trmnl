# Transport feed: live trains, trams and buses as JSON

> The sleep window, the Quiet window and the `asleep` flag described here have since been removed: see the spec
> `feature/remove-sleep-window.md`.

## Problem Statement

The Kindle dashboard needs live departures from four rail stations (Kent House, Clock House, Anerley,
Birkbeck), the Birkbeck tram stop and five nearby bus stops. Terminus can only render data that it fetches
from a URL. No service on the Pi collects these departures, and the stop list can't go in the public repo,
because it would reveal roughly where the household lives.

## Solution

A new **dashboard-feed** container serves `/dashboard.json` and `/health` on the compose network only, with no
published port. Each request returns rail boards split by direction and bus and tram arrivals, built from 10
upstream calls made in parallel. Results are cached briefly, so a second request in the same minute makes no
new calls, and no calls happen in the sleep window. All settings come from one validated `config.yml` on
pi-media. `find-stop` and `find-station` commands turn names into ids. CI builds an arm64 image, scans it,
and publishes it to Docker Hub from main.

## User Stories

1. As the operator, I want all feed settings (keys, stops, stations, schedule, timezone) in one `config.yml`
   validated at start-up, so that a typo stops the container with a message naming the bad field.
2. As the operator, I want clock times in the config to be quoted strings that are validated, so that YAML
   never misreads `06:30` as a number.
3. As the operator, I want `config.yml.template` in git with placeholder stops and keys, so that I can set up
   from scratch without exposing my location.
4. As the operator, I want `find-stop "<name>"` to list matching bus and tram stops with their stop letter,
   direction, routes and NaPTAN id, so that I can pick the right id.
5. As the operator, I want `find-station "<name>"` to return the station's CRS code, so that I can configure
   rail boards.
6. As Terminus, I want `/dashboard.json` to return each configured rail board split into its two directions,
   with the scheduled time, expected time, platform, destination and a status (on time, late, delayed,
   cancelled, no report), so that the screen shows what a station departure board shows.
7. As Terminus, I want split trains and empty boards represented explicitly, so that the template never guesses.
8. As Terminus, I want each bus and tram stop's next arrivals with route, destination and minutes away ("Due"
   under 1 minute), in the configured board order, so that the screen matches the agreed layout.
9. As a household member, I want one failing source (timeout, 429, 5xx, bad JSON) to mark only its own board
   as unavailable, so that the rest of the screen still shows.
10. As the operator, I want at most 4 rail and 6 TfL calls per minute however often Terminus asks, so that
    usage stays at the plan's minimum.
11. As the operator, I want the feed to make no upstream calls between the sleep start and 10 minutes before
    the sleep end, so that no calls are wasted overnight.
12. As Terminus, I want every response to carry a `generated_at` time and each board's `fetched_at`, so that
    stale data is visible.
13. As the operator, I want `/health` to report OK when the server is up and the config is loaded, so that
    the post-deploy smoke check has something to probe.
14. As the operator, I want the dashboard-feed service in docker-compose.yml with no published port, its config
    folder mounted read-only at `/config` and a 128 MB memory limit, so that it fits the Pi.
15. As the operator, I want CI to build the arm64 image, fail on fixable high or critical CVEs, and publish it
    from main to Docker Hub tagged with the SHA and `latest`, so that the Pi only pulls.
16. As the template author, I want the `/dashboard.json` shape fixed by a JSON Schema in the repo, so that the
    screen and the feed cannot drift apart.

## Implementation Decisions

- **Config module**: follows home-monitoring. `get_settings(config_file_path)` runs `yaml.safe_load`, validates
  with pydantic `BaseModel` classes (`tfl`, `rail`, `terminus`, `schedule`, `boards`, `bus_stops`, `weather`,
  `calendar`, `timezone`), and logs the bad field and exits non-zero on error. The `weather` and `calendar`
  blocks are optional until their specs land. The path comes from `--config-file` (default
  `/config/config.yml`). Times use home-monitoring's quoted-string validator.
- **Config location (agreed, moved in #13)**: `containers/terminus-dashboard-feed/config/config.yml` on
  pi-media, the only file in that folder, which is mounted read-only at `/config`. This follows the Pi's
  `containers/<container name>/config` convention and keeps the Terminus data, logs and backups out of the
  feed container. `.env` keeps only
  what Compose needs. The keys are not in `.env`; this corrects the plan's "Before PR 2" line.
- **Sources**: one module per upstream. **tfl** calls `StopPoint/{id}/Arrivals`, once per stop. **rail** calls
  the Rail Data Marketplace Live Departure Board detailed board, once per station, and splits it into two
  directions by a configured list of destination CRS codes per direction. Each source takes an `httpx.AsyncClient`
  and returns a typed board or a `SourceError`; it never raises past its boundary.
- **Clock**: a `Clock` protocol (now in the configured timezone) injected everywhere. There are no direct
  `datetime.now()` calls.
- **Fetch model**: fetch on request, through one cache for the whole refresh with a 60 s TTL counted from the
  refresh's start, so no 60 s span holds more than one refresh (#12; the 30 s first planned allowed two a
  minute). Concurrent requests share one refresh behind a lock. Failures are cached too, so a failing source
  is retried a minute later. Each source keeps its last success time. Bus and tram minutes are worked out
  per request, so they count down between refreshes. Inside the quiet window (sleep start until 10 minutes
  before sleep end, in local wall time) the feed serves the last result flagged `asleep: true` and makes no
  calls. Asleep, minutes keep counting down and an arrival over 2 minutes past its expected time is dropped.
  Started inside the window, it serves every board unavailable with a null `fetched_at`. This settles the
  plan's ambiguity between "fetch when asked" and "a feed schedule".
- **HTTP server**: standard-library `ThreadingHTTPServer`, which runs the async refresh on a dedicated event
  loop. Only `GET /dashboard.json` and `GET /health` exist; everything else returns 404.
- **Contract**: `dashboard-feed/schema/dashboard.schema.json`, validated in tests. Top-level keys:
  `generated_at`, `asleep`, `rail[]` (station, directions[{label, departures[]}], status), `buses[]`
  (naptan_id, stop, letter, towards, status, fetched_at, arrivals[]), `trams[]` (two entries per tram stop,
  outbound then inbound: naptan_id, stop, direction, towards, status, fetched_at, arrivals[]), plus `weather`
  and `calendar`, reserved as nullable. Each arrival has route, destination, minutes and time ("Due" under a
  minute). A stop's stop, letter and towards come from its arrivals, so they are null when it has none (#11).
  Superseded by #67: the Stop identity is kept from the last arrivals, else looked up once from StopPoint (see
  `keep-stop-identity.md`).
  A board's or stop's `fetched_at` is its last successful fetch, or null if it has never had one (#12).
  The TfL key travels in an `app_key` header, never the URL, so the access log can't record it.
- **CLI**: the `dashboard-feed` entry point has the subcommands `serve` (default), `find-stop` and
  `find-station`. Neither needs a config file or key. find-stop searches TfL `StopPoint/Search` (modes bus
  and tram) and walks each match's `StopPoint/{id}` tree, printing bus stops (`NaptanPublicBusCoachTram`)
  and tram stops (`NaptanMetroStation`, the id TfL arrivals use). find-station reads the station names and
  `CrsRef` codes from NaPTAN's public national rail file (`naptan.api.dft.gov.uk`, ATCO area 910; about
  27 MB, spooled to disk and parsed with defusedxml). This replaces the Rail Data Marketplace station
  search the spec first named: no documented RDM search endpoint was found, and TfL carries no CRS codes
  (agreed with the user while building #9).
- **Config shape (#9)**: `tfl.app_key` and `rail.api_key` (secret strings); `schedule.sleep_start`,
  `sleep_end` (quoted "HH:MM") and `refresh_seconds`; `boards`, the rail stations in screen order, each with
  `name`, `crs` and exactly two `directions` of `{label, destinations: [CRS]}`; `bus_stops`, bus and tram
  stops in screen order as `{naptan_id}`; `timezone` (default Europe/London). `terminus`, `weather` and
  `calendar` are optional and loosely typed until their own slices. Unknown keys are refused, and so is a CRS listed under both of a board's directions (#10: a
  departure joins the first direction it matches, so the second would silently stay empty). PyYAML reads
  some unquoted times (`22:00`) as base-60 numbers and others (`06:30`) as strings, so the loader marks
  every unquoted HH:MM and the schedule refuses it, keeping one rule: always quote times.
- **Image and compose**: multi-stage Dockerfile on `python:3.13-slim`, running as non-root uid 1000. Time zone
  data comes from the base image's Debian `tzdata` package, which `zoneinfo` reads first, so no PyPI `tzdata` is
  needed (#13). The runtime stage applies Debian's security updates, because the newest base digest lagged them,
  and removes the base image's unused pip, whose vendored packages Trivy flagged.
  `docker-compose.yml` gains the `dashboard-feed` service (container name `terminus-dashboard-feed`, image
  `docker.io/${DOCKERHUB_USERNAME}/pi-trmnl-dashboard-feed:${DASHBOARD_FEED_VERSION:-latest}`, no ports,
  `${DASHBOARD_FEED_ROOT}/config:/config:ro`, 128 MB, the shared logging anchor). `.env.example` gains these
  variables, and `setup-storage.sh` creates the config folder.
- **CI**: the `checks` workflow gains an `image` job (native arm64 build plus Trivy, `--ignore-unfixed`,
  severity HIGH and CRITICAL) and a `publish` job that runs on main only and is the only job given the
  Docker Hub secrets, which are plain repo secrets (agreed in #13). The image job also starts the built
  container against `config.yml.template` and checks `/health`, uid 1000 and Europe/London. Publish pushes
  the image that job built and scanned, rather than building it again.

## Testing Decisions

- **Single seam**: the `/dashboard.json` handler, called in-process with an injected `Clock` and an
  `httpx.MockTransport` serving recorded fixtures. Tests assert on the returned JSON (validated against the
  schema) and on the number of upstream calls, never on internals.
- **Scenarios**: on time, late, cancelled, delayed, no report, split trains, an empty board, direction
  filtering, "Due" buses, each failure mode per source (timeout, 429, 5xx, bad JSON) leaving the other boards
  intact, two requests in one minute making 10 calls in total, the quiet window crossing midnight, and the
  March and October clock changes.
- The config loader is tested through `get_settings` with good and bad files in tmp_path. find-stop and
  find-station are tested by running the CLI against MockTransport.
- Fixtures are real responses captured once, with personal stop ids replaced by placeholders.
- There is no test prior art in this repo. The pattern comes from home-monitoring's config tests.

## Out of Scope

- Weather and calendar (their own specs). The screen, the Terminus extension and provisioning
  (feature/dashboard-screen).
- Retrying upstream calls within a request. A failure is shown, and the next minute retries naturally.

## Further Notes

- Blocked by: chore/tooling.
- Before this PR: a TfL key regenerated after the leak, a Rail Data Marketplace consumer key, the real
  `config.yml` on pi-media, and `DOCKERHUB_USERNAME`/`DOCKERHUB_TOKEN` in the repo secrets.
- Risk accepted by the user: pi-media is world-readable (mode 777), so the API keys in `config.yml` are readable
  by any process on the Pi.
- Budget correction: the waking window 06:30 to 00:30 is 18 h, so a day is about 6,480 TfL and 4,320 rail
  calls (the plan's table used 16 h). Both are far below the limits.
- Live check on 2026-12-15 against the Rail Data Marketplace:
  - The endpoint, the `x-apikey` header and the field names all match the fixtures.
  - The default of 10 rows could leave a direction empty, so every rail call now asks for 25, RDM's cap (#30).
  - For #12: an unavailable board's `fetched_at` is now its last successful fetch, null when there is none
    (settled in #12's design).
  - For #13: the image needs time zone data, and the README must cover `config.yml`, `serve --port` and
    `find-stop` / `find-station`, as #13's README criterion details (including which keys go where).
