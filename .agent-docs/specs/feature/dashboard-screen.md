# Dashboard screen on Terminus, provisioned from config

> The sleep window, the Quiet window and the `asleep` flag described here have since been removed: see the spec
> `feature/remove-sleep-window.md`.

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
2. As the developer, I want the render time on the Pi measured, so that the time from the :00 fetch to the
   Kindle's fetch slot (first planned as :10) is known to fit, or the offset is changed in config.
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
10. As a household member, I want rail cards set in a Rail Alphabet look-alike and the tram and bus panels in a
    Johnston look-alike (Railway), so that each board reads like the operator's own signs.
11. As a household member, I want each tram stop as one card listing its next trams with their destinations, so
    that I see where each tram goes instead of "Outbound" and "Inbound".
12. As a household member, I want the weather split into Today (today's high, low, rain chance and the coming
    hours) and Upcoming (the following days), so that today's weather is not repeated as a day row. Until 06:00,
    Upcoming starts with the current day.
13. As a household member, I want the screen landscape and complete on the Kindle held sideways, so that nothing
    is cropped or squashed.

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
  idempotent: it looks things up by name ("Dashboard", "Home") and patches rather than creates.
  The screen is the one the extension renders into, `extension-<name>`, never one of its own. It first appears
  when the extension's first scheduled run finishes, so on a fresh Terminus provision polls for it (up to about
  2 minutes) before building the playlist. Login details come from the `terminus` block in `config.yml`.
- **Fonts** (ADR 0003): rail cards use British Rail Light (normal) and Dark (bold), from Strathpeffer Junction
  under CC BY-NC-ND 4.0. Tram cards and the bus panel use Railway (OFL 1.1), and Chromium fakes its bold. The
  header and weather keep DejaVu Sans. The files are committed unchanged, with no conversion, subsetting or
  renaming, in `src/dashboard_feed/fonts/` with the OFL text and a `NOTICE.md`, so `uv_build` packages them into
  the image. The feed answers `/fonts/<name>` for a fixed list only, with the font content type and
  `Access-Control-Allow-Origin: *`, and 404 for anything else. The `@font-face` rules, in the feed's `/fonts/screen.css` that the template links (see Sanitizer), load them from
  `http://dashboard-feed:8080/fonts/` with `font-display: swap`, and each stack ends in DejaVu Sans, which is
  about 15% wider. A late or missing font therefore falls back silently, never to blank text, and never
  overflows more than CI allows. None of the fonts has a straight apostrophe (U+0027), so that one character
  comes from DejaVu Sans.
- **Kindle model** (found on the Pi, #17): Terminus lays out a model whose rotation is 90 in a viewport with width
  and height swapped, then rotates the screenshot, and the KOReader plugin stretches whatever image it gets to the
  Kindle's portrait panel. The stock `amazon_kindle_paperwhite_7th_gen` model (1448x1072, rotation 90) therefore
  crops the landscape layout. `provision` creates or updates its own model, `pi_trmnl_kindle_landscape`: the stock
  model's fields with width 1072, height 1448, rotation 90 and scale factor 1.0, so Terminus lays the page out at
  1448x1072 (as CI renders it) and sends a 1072x1448 image the Kindle shows upright when held with its top edge to
  the left. It assigns that model to the device and the extension. Terminus keeps one `extension-<name>` screen per
  model, so the screen is found by name and model. Terminus's daily model sync leaves a model of its own alone.
- **Sanitizer** (found on the Pi, #17): Terminus passes the rendered template through the `sanitize` gem (RELAXED
  plus its `config/sanitize.yml`), which keeps `<link>` and `@font-face` but strips any CSS property not on its list,
  including `src`, `font-display` and `zoom`. So the `@font-face` rules live in `/fonts/screen.css`, served by the feed
  and linked from the template, and a test checks the template's inline CSS against a committed copy of the list.
- **Terminus's page** (found on the Pi, #17): Terminus places the template inside a page that loads the TRMNL framework
  (`plugins.css` and `plugins.js` from trmnl.com), and photographs it once the network goes quiet. The framework's
  `.title` rule set every card title in its own font, so the screen's root has the id `dash`. Every rule is scoped
  under it, and `#dash *` reverts all other styles. A test draws the screen under a hostile copy of such rules and
  expects the same picture. A font can be loaded but not yet drawn when the network goes quiet, so a short script
  keeps a request to the feed's `/fonts/settle` open until every screen font is drawn, and the feed answers it
  after 5 seconds anyway.
- **Trams**: the feed emits one `tram_stop` per stop (`naptan_id`, `stop`, `status`, `fetched_at`, `arrivals`), both
  directions' arrivals merged and sorted soonest first, each with its destination. A tram stop is one card
  (`TRAM_CARDS = 1`), so config validation, Setup and the README count it once. Stop identity keeps only a tram
  stop's name. The card shows the 3 soonest arrivals.
- **Rail label**: the title shows the direction's label exactly as configured, with no "to" added.
- **Weather**: the sidebar has a "Today" heading carrying `days[0]`'s high, low and rain chance, then the hourly
  rows, and an "Upcoming" heading with `days[1:]`, or all of `days` until 06:00.
- **Smoke check**: `scripts/smoke-check.sh`, run on the Pi. It runs `curl` against `/health` through
  `docker compose exec`. It reads the updated time of the landscape model's screen straight from Terminus's database
  with `psql`, so it needs no Terminus login. If a Terminus upgrade renames the `screen` or `model` table, it fails
  with a psql error.

## Testing Decisions

- The template seam: render from the contract fixtures (including all-boards-failed, stale weather and a
  maximum-length board) and assert on the rendered HTML text and the absence of overflow. CI keeps the PNG for
  visual review.
- The provision seam: the `provision` command against a MockTransport that fakes the confirmed Terminus API.
  Tests cover first run (creates everything), re-run (updates only), a changed sleep window, Terminus
  unreachable, and bad credentials.
- The font seam: a feed test for the `/fonts/` route (listed names, headers, unknown names, traversal), and a test
  that every `@font-face` URL in the template names a file the feed serves. In the browser tests and
  `tools/screen.py`, Playwright routes `http://dashboard-feed:8080/fonts/*` to the committed files, waits for
  `document.fonts.ready`, and fails when either family did not load.
- The smoke check is manual and run on the Pi after deploy, and recorded in the PR.

## Out of Scope

- Calendar content (feature/calendar). Kindle fetch timing (feature/kindle-sync).
- Any Terminus code change or fork.

## Further Notes

- Blocked by: feature/weather.
- Render CPU use on the Pi is checked after the first deploy (the worker's limit is 1 GB and 1 CPU).

### Spike findings (#15, 16 Dec 2026, Terminus 0.86.0 on the Pi)

No fallback is needed, so there is no ADR. Every call was tried with a throwaway "spike" extension, screen and
playlist on model 5 (Kindle PW 7th Gen, 1448x1072, 8-bit), all deleted afterwards.

**Schedule.** Observed: with `unit: "minute"` and `interval: 1` it rendered 12 times in 12 minutes. From the
0.86.0 source: that setting becomes the sidekiq-scheduler cron `*/1 * * * *` (`interval` 0..59 means every N
minutes), and each run re-fetches every exchange before rendering (`Generators::Poll`), so the screen never shows
stale cached data unless the fetch fails. A failed fetch keeps the last data and records the failure under the
exchange's `errors`.

**Internal hostname.** An exchange with `template: http://dashboard-feed:8080/dashboard.json` fetched in under
1 s with no errors. The fetcher is a plain HTTP client with no host allowlist. The JSON is exposed to Liquid as
`source_1`.

**Render time.** Measured from the :00 tick to the screen upsert, in second-resolution worker logs, over 12
renders of a trivial template (14, 15, 15, 15, 15, 15, 15, 15, 16, 16, 16 and 19 s): median 15 s, max 19 s,
min 14 s. The first scheduled run after the extension was created was cold and took 23 s. The fetch takes under
1 s, so nearly all of it is the Chromium screenshot. The renderer used about 540 MiB of its 1 GiB limit. The :10
Kindle slot does not fit, so it moves to **:30** (see feature/kindle-sync, Further Notes). #17's smoke check
re-measures with the real template and moves the slot again if renders end later than about :25, so that the
fetch keeps a 5 s margin.

**Confirmed API calls.** All take the `Authorization` header with the bare access token (no `Bearer`).
`POST /login` returns `access_token` (30 min) and `refresh_token` (14 days). `POST /api/jwt` needs both:
the access token in the header and `refresh_token` in the body. It returns a new pair.

| Resource | Call | Body and notes |
|---|---|---|
| Any | `GET /api/devices`, `/api/extensions`, `/api/screens`, `/api/playlists` | Each returns `{"data": [..]}` with every record. No name filter was tried, so provision lists them and matches `name` itself. |
| Model | `GET /api/models` | Look up the Kindle's model by `name` (`amazon_kindle_paperwhite_7th_gen`), not by id. |
| Extension | `POST /api/extensions` | `{"model_ids": [..], "extension": {"name", "label", "kind": "poll", "mode": "text", "unit": "minute", "interval": 1, "template"}}`. Creating it also creates its schedule. |
| Extension | `PATCH /api/extensions/:id` | Replaces `model_ids` and `device_ids` with what is sent, `[]` when left out, which silently stops rendering. Always send them. |
| Extension | `DELETE /api/extensions/:id` | Removes the schedule, but leaves the extension's screen behind. |
| Exchange | `POST /api/extensions/:id/exchanges` | `{"exchange": {"template": "<url>"}}`. Fetches straight away. `GET .../exchanges` shows `data`, `errors` and `refreshed_at`. |
| Screen | `POST`, `PATCH /api/screens/:id` | `{"screen": {"model_id", "name", "label", "content"}}`. An extension renders into its own screen, named `extension-<name>`, which first appears when the first scheduled run finishes, not at creation. Provision finds that screen by name rather than creating one. |
| Playlist | `POST /api/playlists` | `{"playlist": {"name", "label", "items": [{"screen_id"}]}}` |
| Playlist | `PATCH /api/playlists/:id` | `name` is required on every PATCH, despite the docs. `items` replaces the whole list. |
| Screen, playlist | `DELETE /api/screens/:id`, `DELETE /api/playlists/:id` | Both return 200. Used in the spike's cleanup. |
| Device | `PATCH /api/devices/:id` | `{"device": {"refresh_rate": 60, "sleep_start_at": "00:30", "sleep_stop_at": "06:30"}}`. `HH:MM` is accepted and stored as `HH:MM:SS`. `playlist_id` assigns a playlist. `playlist_id: null` is refused (422). The only way to unassign is to delete the playlist (FK `on_delete: set_null`). |

### Screen layout (#16, agreed 18 Dec 2026 from the owner's mockup)

The mockup is not committed: it shows real stops and personal calendar entries.

- **Header**, full width: the clock (`HH:MM`) and the long date from `generated_at`. On the right are the current
  temperature, the conditions in words (from the `icon` enum) and today's high and low.
- **Left two-thirds**: one card per rail direction, then one per tram direction, in a two-column grid. Each card
  has a title row: the station or stop name in bold, with "to `<label>`" or "to `<towards>`" on the right; a tram direction with
  nothing due, whose `towards` the feed does not know, says "to Outbound" or "to Inbound". Rail rows
  show the scheduled time in bold, then the destination, ellipsised when too long, with the portions of a train
  that divides joined by " & ". The status is on the right: "On time", "Cancelled" struck through, the expected
  time inverted when late or delayed, and "No report". Tram rows show `time` ("Due" or "9 min") and the
  destination. Each card shows 3 rows.
- **Buses card**, full width under the grid: one row per bus stop. A row shows the letter in bold, the stop name,
  "→ `<towards>`", then up to 3 arrivals, each a bordered route badge followed by the minutes.
- **Right third**: a "Weather" list of the forecast days (day name, high / low, rain %, conditions). This is where
  "Coming up" goes when feature/calendar lands. "Updated HH:MM:SS" is shown at the bottom.
- **Unavailable and stale**: an unavailable board says "Unavailable", and adds "last updated HH:MM" when its
  `fetched_at` is set, so it is never blank. When the weather is stale, it carries an inverted "STALE · HH:MM"
  tag. When it is unavailable, it says "Weather unavailable". The template trusts `status` and `stale`: it works
  out no ages of its own. A board that answered with nothing on its way says "No departures" or
  "No arrivals".
- **Capacity**: the screen holds at most 8 cards (rail directions plus tram directions) and 5 bus stops. The
  maximum-length fixture fills exactly that with the longest names and must not overflow. Station, stop and
  destination names too long for their place are ellipsised, as for rail destinations. A larger fixture must
  fail the CI job. Config validation and Setup refuse configs beyond this (feature/screen-capacity, #66).
- **Not in this slice**: hourly weather and a "rain stops ~HH:MM" hint need data the feed does not have
  (follow-up issue).
