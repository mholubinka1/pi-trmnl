# Dashboard screen on Terminus, provisioned from config

## Problem Statement

The feed's JSON is never shown on the Kindle. Terminus needs an extension that polls the feed every minute and
renders it into the agreed single screen, plus a "Home" playlist assigned to the Kindle. Setting this up by hand
in the Terminus UI would drift from the schedule in `config.yml`. The plan also relies on several Terminus
behaviours that nobody has checked: an every-minute extension schedule, API access to extensions and playlists,
and fetching a URL on the internal Docker network.

## Solution

First, a spike confirms those Terminus behaviours and measures how long a render takes on the Pi. Then a Liquid
template renders the agreed layout from `/dashboard.json`, and CI attaches a screenshot of it to every PR. A
`provision` command reads `config.yml` and creates or updates, through the Terminus HTTP API, the extension,
its every-minute schedule, the screen, the "Home" playlist, and the device's sleep window and refresh rate.
Until the calendar lands, the calendar strip shows weather only.

## User Stories

1. As the developer, I want a short spike to confirm that Terminus supports an every-minute extension schedule,
   that its API can create and update extensions, playlists and device settings, and that its renderer can
   fetch `http://dashboard-feed:<port>/dashboard.json`, so that a "no" is found before the template is built.
2. As the developer, I want the render time on the Pi measured, so that the :00 fetch to :10 Kindle slot is
   known to fit, or the offset is changed in config.
3. As a household member, I want one screen at 1448x1072 showing the rail boards by direction, trams, buses
   and a weather strip in the agreed order, so that I can see everything at a glance.
4. As a household member, I want unavailable or stale boards shown as such rather than blank or wrong, so that
   I can trust what is on screen.
5. As a reviewer, I want CI to render the template from fixture JSON at 1448x1072 in 16 greys and attach the
   PNG to the run, failing when the template errors or text overflows its board, so that layout changes are
   visible in the PR.
6. As the operator, I want `docker compose run --rm dashboard-feed provision` to create or update the
   extension, its schedule, the screen, the "Home" playlist and the Kindle's assignment, so that nothing is set
   by hand in the UI.
7. As the operator, I want `provision` to write the config's sleep window and refresh rate to the Kindle's
   `sleep_start_at`, `sleep_stop_at` and `refresh_rate`, so that the feed and Terminus agree from one source.
8. As the operator, I want `provision` to be safe to re-run (it updates in place and creates no duplicates),
   and to stop with a clear error if Terminus is unreachable or the login fails, so that a deploy can always
   run it.
9. As the operator, I want a post-deploy smoke check that `/health` answers and the Terminus screen was
   updated in the last 2 minutes, so that I know the deploy worked.

## Implementation Decisions

- **Spike first**: the result is written up in this spec's Further Notes (and in an ADR if it changes the
  design). If an every-minute schedule is unsupported, the fallback is to have the feed push to a Terminus
  "static" extension. If an internal hostname is refused, the fallback is a fixed compose network alias with
  an allowlist.
- **Template**: Liquid, the only Terminus-supported option, kept in `dashboard-feed/templates/`. The same file
  is read by `provision` and by the CI render, so there is one copy.
- **CI `template` job**: renders the template with python-liquid against the contract fixtures, opens the
  result with Playwright Chromium at 1448x1072, quantises it to 16 greys, uploads it as an artifact, and fails
  on a Liquid error or any element whose `scrollHeight` is greater than its `clientHeight`.
- **provision module**: a `TerminusClient` (httpx) wrapping only the API calls the spike confirmed. It is
  idempotent: it looks things up by name ("Dashboard", "Home") and patches rather than creates. Login details
  come from the `terminus` block in `config.yml`.
- **Smoke check**: `scripts/smoke-check.sh`, run on the Pi. It runs `curl` against `/health` through
  `docker compose exec`, and checks the screen's updated time through the Terminus API.

## Testing Decisions

- The template seam: render from the contract fixtures (including all-boards-failed, stale weather and a
  maximum-length board) and assert on the rendered HTML text and the absence of overflow. CI keeps the PNG for
  visual review.
- The provision seam: the `provision` command against a MockTransport that fakes the confirmed Terminus API.
  Tests cover first run (creates everything), re-run (updates only), a changed sleep window, Terminus
  unreachable, and bad credentials.
- The smoke check is manual and run on the Pi after deploy, and recorded in the PR.

## Out of Scope

- Calendar content (feature/calendar). Kindle fetch timing (feature/kindle-sync).
- Any Terminus code change or fork.

## Further Notes

- Blocked by: feature/weather.
- Render CPU use on the Pi is checked after the first deploy (the worker's limit is 1 GB and 1 CPU).
