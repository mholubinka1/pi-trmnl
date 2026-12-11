# Issues: feature/transport-feed

## Validated config and the find-stop / find-station commands

**GitHub issue**: not yet published

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5

### What to build

`get_settings` loading and validating `config.yml` with pydantic (home-monitoring's pattern), a placeholder
`config.yml.template`, and the `dashboard-feed` CLI with `find-stop` and `find-station`, which look up TfL stops
and rail CRS codes by name.

### Acceptance criteria

- [ ] Given a valid config.yml, when the feed starts with --config-file, then settings load with no error.
- [ ] Given a config with a missing tfl.app_key, when the feed starts, then it logs the field name and exits non-zero.
- [ ] Given a schedule time written unquoted as 06:30, when the feed starts, then validation fails with a message asking for a quoted string.
- [ ] Given `find-stop "Birkbeck Station"` against recorded TfL search fixtures, when it runs, then it lists each bus and tram stop with letter, towards, routes and NaPTAN id.
- [ ] Given `find-station "Kent House"`, when it runs, then it prints KTH.
- [ ] Given config.yml.template, when gitleaks and a reviewer read it, then it holds only placeholders.

---

## Rail boards by direction in /dashboard.json

**GitHub issue**: not yet published

**Blocked by**: Validated config and the find-stop / find-station commands

**User stories**: 6, 7, 9, 12, 13, 16

### What to build

The HTTP server with `/dashboard.json` and `/health`, the JSON Schema contract, the injected Clock, and the
rail source: one detailed Live Departure Board call per station, split into two directions by configured
destination CRS lists, with per-board failure isolation.

### Acceptance criteria

- [ ] Given recorded boards for four stations, when Terminus GETs /dashboard.json, then each station appears with two directions, each departure having scheduled, expected, platform, destination and status, and the response validates against the schema.
- [ ] Given a board with on-time, late, delayed, cancelled and no-report services, when the JSON is built, then each status is reported correctly.
- [ ] Given a split train, when the JSON is built, then both portions' destinations are shown on the one departure.
- [ ] Given a station with no departures, when the JSON is built, then its directions are present and empty, not missing.
- [ ] Given one station's call times out (or returns 429, 5xx or bad JSON), when the JSON is built, then only that board has status unavailable and the others are intact.
- [ ] Given any response, when I read it, then it has generated_at and each board has fetched_at in Europe/London.
- [ ] Given the server is running with config loaded, when I GET /health, then it returns 200 OK; and any other path returns 404.

---

## Bus and tram arrivals in /dashboard.json

**GitHub issue**: not yet published

**Blocked by**: Rail boards by direction in /dashboard.json

**User stories**: 8, 9

### What to build

The tfl source: one `StopPoint/{id}/Arrivals` call per configured bus stop and the tram stop, served as
next arrivals with route, destination and minutes away, in the configured board order.

### Acceptance criteria

- [ ] Given recorded arrivals for 5 bus stops and the tram stop, when Terminus GETs /dashboard.json, then each stop shows its next arrivals with route, destination and minutes, in config order.
- [ ] Given an arrival under 60 s away, when the JSON is built, then its time is "Due".
- [ ] Given one stop's call fails, when the JSON is built, then only that stop is unavailable and rail and other stops are intact.

---

## Call budget: brief cache and the quiet window

**GitHub issue**: not yet published

**Blocked by**: Bus and tram arrivals in /dashboard.json

**User stories**: 10, 11

### What to build

A per-source cache (30 s TTL for transport) shared by concurrent requests, and the quiet window, from sleep
start to 10 minutes before sleep end, in which the last result is served with `asleep: true` and no calls are
made.

### Acceptance criteria

- [ ] Given two GETs to /dashboard.json in the same minute, when both complete, then exactly 4 rail and 6 TfL upstream calls were made.
- [ ] Given two concurrent GETs, when both complete, then they share one refresh.
- [ ] Given the clock at 03:00, when Terminus GETs /dashboard.json, then no upstream call is made and the response has asleep true.
- [ ] Given the clock at 06:20 with sleep ending at 06:30, when Terminus GETs /dashboard.json, then fresh calls are made.
- [ ] Given the March and October clock-change nights, when the clock crosses 00:30 and 06:20 local time, then the window starts and ends at the right local times.

---

## dashboard-feed container on the Pi, published by CI

**GitHub issue**: not yet published

**Blocked by**: Call budget: brief cache and the quiet window

**User stories**: 14, 15

### What to build

A multi-stage non-root Dockerfile, the `dashboard-feed` compose service (no ports, `/config` read-only,
128 MB), the new variables in `.env.example`, and CI `image` (arm64 build plus Trivy) and `publish` (main only,
Docker Hub, SHA and latest) jobs. Deployed to the Pi.

### Acceptance criteria

- [ ] Given a PR, when the image job runs, then it builds natively on arm64 and fails on a fixable HIGH or CRITICAL CVE.
- [ ] Given a merge to main, when publish runs, then docker.io/<user>/pi-trmnl-dashboard-feed has :<sha> and :latest, and no other job can read the Docker Hub secrets.
- [ ] Given the Pi after `docker compose pull dashboard-feed && docker compose up -d`, when I `docker compose exec web curl http://dashboard-feed:<port>/dashboard.json`, then it returns live transport JSON.
- [ ] Given the running stack, when I list host ports, then dashboard-feed publishes none.
- [ ] Given the container, when I inspect it, then it runs as uid 1000 with a 128 MB limit and config mounted read-only.

---
