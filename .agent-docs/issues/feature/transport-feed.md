> Work complete — PR ready to merge.

# Issues: feature/transport-feed

## Validated config and the find-stop / find-station commands

**GitHub issue**: #9

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5

### What to build

`get_settings` loading and validating `config.yml` with pydantic (home-monitoring's pattern), a placeholder
`config.yml.template`, and the `dashboard-feed` CLI with `find-stop` and `find-station`, which look up TfL stops
and rail CRS codes by name.

### Acceptance criteria

- [x] Given a valid config.yml, when the feed starts with --config-file, then settings load with no error.
- [x] Given a config with a missing tfl.app_key, when the feed starts, then it logs the field name and exits non-zero.
- [x] Given a schedule time written unquoted as 06:30, when the feed starts, then validation fails with a message asking for a quoted string.
- [x] Given `find-stop "Birkbeck Station"` against recorded TfL search fixtures, when it runs, then it lists each bus and tram stop with letter, towards, routes and NaPTAN id.
- [x] Given `find-station "Kent House"`, when it runs, then it prints KTH.
- [x] Given config.yml.template, when gitleaks and a reviewer read it, then it holds only placeholders.

---

## Rail boards by direction in /dashboard.json

**GitHub issue**: #10

**Blocked by**: #9

**User stories**: 6, 7, 9, 12, 13, 16

### What to build

The HTTP server with `/dashboard.json` and `/health`, the JSON Schema contract, the injected Clock, and the
rail source: one detailed Live Departure Board call per station, split into two directions by configured
destination CRS lists, with per-board failure isolation.

### Acceptance criteria

- [x] Given recorded boards for four stations, when Terminus GETs /dashboard.json, then each station appears with two directions, each departure having scheduled, expected, platform, destination and status, and the response validates against the schema.
- [x] Given a board with on-time, late, delayed, cancelled and no-report services, when the JSON is built, then each status is reported correctly.
- [x] Given a split train, when the JSON is built, then both portions' destinations are shown on the one departure.
- [x] Given a station with no departures, when the JSON is built, then its directions are present and empty, not missing.
- [x] Given one station's call times out (or returns 429, 5xx or bad JSON), when the JSON is built, then only that board has status unavailable and the others are intact.
- [x] Given any response, when I read it, then it has generated_at and each board has fetched_at in Europe/London.
- [x] Given the server is running with config loaded, when I GET /health, then it returns 200 OK; and any other path returns 404.

---

## Bus and tram arrivals in /dashboard.json

**GitHub issue**: #11

**Blocked by**: #10

**User stories**: 8, 9

### What to build

The tfl source: one `StopPoint/{id}/Arrivals` call per configured bus stop and the tram stop, served as
next arrivals with route, destination and minutes away, in the configured board order.

### Acceptance criteria

- [x] Given recorded arrivals for 5 bus stops and the tram stop, when Terminus GETs /dashboard.json, then each stop shows its next arrivals with route, destination and minutes, in config order.
- [x] Given an arrival under 60 s away, when the JSON is built, then its time is "Due".
- [x] Given one stop's call fails, when the JSON is built, then only that stop is unavailable and rail and other stops are intact.

---

## Call budget: brief cache and the quiet window

**GitHub issue**: #12

**Blocked by**: #11

**User stories**: 10, 11

### What to build

One cache for the whole refresh (60 s TTL from the refresh's start) shared by concurrent requests, and the
quiet window, from sleep start to 10 minutes before sleep end, in which the last result is served with
`asleep: true` and no calls are made.

Notes from the live Rail Data Marketplace check on 2026-12-15:

- **Settled in design:** an unavailable board's or stop's `fetched_at` is the time of its last successful
  fetch, or null if it has never had one (a schema change). The TTL is 60 s, not 30 s, so the budget holds
  however often Terminus asks. Asleep, bus and tram minutes keep counting down and an arrival over 2 minutes
  past its expected time is dropped.
- **Each rail call asks for 25 services** (`numRows=25`), the most RDM returns (#30).

### Acceptance criteria

- [x] Given two GETs to /dashboard.json within 60 s, when both complete, then exactly 4 rail and 6 TfL upstream calls were made.
- [x] Given two concurrent GETs, when both complete, then they share one refresh.
- [x] Given the clock at 03:00, when Terminus GETs /dashboard.json, then no upstream call is made and the response has asleep true.
- [x] Given the clock at 06:20 with sleep ending at 06:30, when Terminus GETs /dashboard.json, then fresh calls are made.
- [x] Given the March and October clock-change nights, when the clock crosses 00:30 and 06:20 local time, then the window starts and ends at the right local times.
- [x] Given a refresh at which a board's call fails, when Terminus GETs /dashboard.json, then that board is unavailable with fetched_at the time of its last success, or null if it has never had one.
- [x] Given a cached refresh, when Terminus GETs /dashboard.json 40 s later, then bus and tram minutes have counted down.
- [x] Given the quiet window, when an arrival's expected time is over 2 minutes past, then it is left out, and arrivals before that count down to "Due".
- [x] Given the feed started inside the quiet window, when Terminus GETs /dashboard.json, then no upstream call is made and every board and stop is unavailable with fetched_at null.

---

## dashboard-feed container on the Pi, published by CI

**GitHub issue**: #13

**Blocked by**: #12

**User stories**: 14, 15

### What to build

A multi-stage non-root Dockerfile, the `dashboard-feed` compose service (no ports, its own
`containers/terminus-dashboard-feed/config` folder on pi-media mounted read-only at `/config`, 128 MB), the new
variables in `.env.example`, and CI `image` (arm64 build plus Trivy) and `publish` (main only,
Docker Hub, SHA and latest) jobs. Deployed to the Pi.

### Acceptance criteria

- [x] Given a PR, when the image job runs, then it builds natively on arm64 and fails on a fixable HIGH or CRITICAL CVE.
- [x] Given a merge to main, when publish runs, then `docker.io/<user>/pi-trmnl-dashboard-feed` has `:<sha>` and `:latest`, and no other job can read the Docker Hub secrets.
- [x] Given the Pi after `docker compose pull dashboard-feed && docker compose up -d`, when I `docker compose exec web curl http://dashboard-feed:<port>/dashboard.json`, then it returns live transport JSON.
- [x] Given the running stack, when I list host ports, then dashboard-feed publishes none.
- [x] Given the container, when I inspect it, then it runs as uid 1000 with a 128 MB limit and config mounted read-only.
- [x] Given the container, when it works out London time, then it resolves Europe/London from time zone data shipped in the image (for example the tzdata package), with no host zoneinfo mounted.
- [x] Given the README, when someone sets up dashboard-feed, then it covers config.yml (copied from the template, with the TfL app_key and the RDM Live Departure Board consumer key as rail.api_key; the consumer secret is unused), serve --port, and find-stop / find-station.

---
