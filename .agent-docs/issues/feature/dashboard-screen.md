> Work complete — PR ready to merge.

# Issues: feature/dashboard-screen

## Spike: confirm Terminus extension behaviour and measure render time

**GitHub issue**: #15

**Blocked by**: None

**User stories**: 1, 2

### What to build

On the Pi, by hand, confirm that Terminus supports an every-minute extension schedule, that its HTTP API
can create and update extensions, screens, playlists and device sleep/refresh settings, and that its renderer
can fetch the feed by its internal compose hostname. Time a render. Record the findings in the spec, and in an
ADR if a fallback is needed.

### Acceptance criteria

- [x] Given a throwaway extension polling dashboard-feed every minute, when I watch for 5 minutes, then it renders 5 times, or the spec records the fallback chosen.
- [x] Given the Terminus API docs and a test call, when I try create/update for extension, screen, playlist and device settings, then each confirmed call is listed in the spec.
- [x] Given 10 renders, when I time them from worker logs, then the median and maximum are recorded and the :10 Kindle slot is confirmed or adjusted.

---

## Dashboard Liquid template with a CI screenshot

**GitHub issue**: #16

**Blocked by**: #15

**User stories**: 3, 4, 5

### What to build

The Liquid template for the agreed single screen (rail by direction, trams, buses, weather strip) at
1448x1072, and a CI `template` job that renders it from the contract fixtures with python-liquid and Playwright,
quantises to 16 greys, attaches the PNG and fails on errors or overflow.

### Acceptance criteria

- [x] Given the normal fixture, when the template job runs, then a 1448x1072 16-grey PNG is attached to the run.
- [x] Given a fixture where every board failed, when rendered, then each board says unavailable and nothing is blank.
- [x] Given stale weather, when rendered, then the strip shows it is stale.
- [x] Given a maximum-length board fixture, when rendered, then no element overflows; and a deliberately oversized fixture fails the job.
- [x] Given a Liquid syntax error, when the template job runs, then it fails.

---

## provision command, post-deploy smoke check and screen fonts

**GitHub issue**: #17

**Blocked by**: #16

**User stories**: 6, 7, 8, 9, 10

### What to build

`dashboard-feed provision`: an idempotent TerminusClient that creates or updates the extension (with
the template and every-minute schedule), the screen, the "Home" playlist and the Kindle's assignment, and writes
the config's sleep window and refresh rate to the device. Also `scripts/smoke-check.sh` and README deploy steps.

It also covers:

- A `terminus` block in `config.yml` and `config.yml.template` with the server URL and login that provision uses,
  checked at load like the rest of the config.
- A parity check that Terminus renders the template the way CI does. Terminus uses Ruby Liquid, but CI uses
  python-liquid. The template's filters (`escape`, `slice`, `date`, `join`, `capitalize`) all exist in both, but
  `date` formats and `slice` on strings can differ. The renderer already has DejaVu Sans.
- README steps for the Kindle client: install the stock TRMNL KOReader plugin and point it at Terminus.
  Patching the plugin stays in feature/kindle-sync (#18).
- Screen fonts (ADR 0003). Rail cards use the Rail Alphabet look-alike (British Rail Light for normal text, Dark
  for bold), and tram cards and the bus panel use Railway. The header and weather keep DejaVu Sans. The font
  files are committed unchanged in `src/dashboard_feed/fonts/`, with the OFL text and a `NOTICE.md`. The feed
  serves a fixed list of them at `/fonts/<name>` with `Access-Control-Allow-Origin: *`. The template loads them
  with `@font-face` from `http://dashboard-feed:8080/fonts/` and `font-display: swap`, and every font stack ends
  in DejaVu Sans. In CI and `tools/screen.py`, Playwright serves those URLs from the committed files, and the
  render fails if either font did not load.
- Found on the Pi (see the spec's Kindle model and Sanitizer decisions): `provision` manages its own Kindle model,
  `pi_trmnl_kindle_landscape` (1072x1448, rotation 90), so the landscape screen is complete and upright on the
  Kindle; and the `@font-face` rules move to `/fonts/screen.css`, which the template links, because Terminus's
  sanitizer strips `src` from inline CSS.
- Screen changes agreed after the first Kindle photo: one card per tram stop with both directions' next trams and
  their destinations (the feed merges them; a tram stop is one card), the rail direction label shown as written
  (no doubled "to"), and the weather split into Today and Upcoming.

From the #15 spike (see the spec's Spike findings for the full call list):

- `PATCH /api/extensions/:id` replaces `model_ids` and `device_ids`, `[]` when left out. Always send them.
- `PATCH /api/playlists/:id` needs `name` every time, and `items` replaces the whole list.
- The extension renders into its own screen, `extension-<name>`. Look it up by name rather than creating one.
  It first appears when the extension's first scheduled run finishes, so on a fresh Terminus poll for it (up
  to about 2 minutes) before building the playlist.
- A device's `playlist_id` can't be set back to null through the API.
- The smoke check re-measures render time with the real template. Renders ending after about :25 move the
  Kindle's :30 slot (feature/kindle-sync).

### Acceptance criteria

- [x] Given an empty Terminus (faked), when provision runs, then it creates the extension, schedule, screen, Home playlist and assignment, and sets sleep_start_at 00:30, sleep_stop_at 06:30 and refresh_rate.
- [x] Given everything already exists, when provision runs again, then it updates in place and creates nothing new.
- [x] Given the sleep window changes in config.yml, when provision runs, then only the device's sleep settings change.
- [x] Given Terminus is unreachable or the login is wrong, when provision runs, then it exits non-zero with a message saying which.
- [x] Given a config.yml with no `terminus` block or a bad field in it, when provision runs, then it exits non-zero with a message naming the field.
- [x] Given the feed, when `/fonts/<name>` is requested for a listed font, then it answers 200 with the file, its font content type and Access-Control-Allow-Origin *; and any other name under `/fonts/`, including a path traversal attempt, gets 404.
- [x] Given the template, when its linked stylesheet's @font-face URLs are read, then each names a file the feed serves; and no CSS property in the template's inline styles is one Terminus's sanitizer strips.
- [x] Given any fixture, when the template job renders it, then rail cards are set in the Rail Alphabet look-alike, tram cards and the bus panel in Railway, the header and weather in DejaVu Sans, and nothing overflows; and if either font fails to load, the job fails.
- [x] Given an empty Terminus (faked), when provision runs, then it creates the pi_trmnl_kindle_landscape model from the stock Kindle model (1072x1448, rotation 90, scale 1.0), assigns it to the Kindle and the extension, and puts that model's extension-dashboard screen in Home; run again, it updates the model in place.
- [x] Given a tram stop with trams due both ways, when the feed answers, then it gives one entry for the stop with every arrival soonest first, each with its destination; and the screen shows one card for it with the 3 soonest.
- [x] Given config.yml with tram stops, when the feed starts or Setup offers stops, then each tram stop counts as one card.
- [x] Given a direction labelled "to London Victoria", when the screen renders, then its title reads "to London Victoria" once.
- [x] Given a forecast, when the screen renders, then a Today section shows today's high, low and rain chance above the hourly rows, and an Upcoming section shows the following days without today.
- [x] Given the deployed Terminus, when it renders the template from the live feed, then there is no Liquid error and the screen matches CI's render of the same JSON, fonts included, with nothing overflowing.
- [x] Given a deploy on the Pi, when I run provision and then smoke-check.sh, then /health answers, the screen updated within 2 minutes, and the Kindle shows the live screen.

---
