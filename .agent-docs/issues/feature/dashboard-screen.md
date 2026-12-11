# Issues: feature/dashboard-screen

## Spike: confirm Terminus extension behaviour and measure render time

**GitHub issue**: not yet published

**Blocked by**: None

**User stories**: 1, 2

### What to build

On the Pi, by hand, confirm that Terminus supports an every-minute extension schedule, that its HTTP API
can create and update extensions, screens, playlists and device sleep/refresh settings, and that its renderer
can fetch the feed by its internal compose hostname. Time a render. Record the findings in the spec, and in an
ADR if a fallback is needed.

### Acceptance criteria

- [ ] Given a throwaway extension polling dashboard-feed every minute, when I watch for 5 minutes, then it renders 5 times, or the spec records the fallback chosen.
- [ ] Given the Terminus API docs and a test call, when I try create/update for extension, screen, playlist and device settings, then each confirmed call is listed in the spec.
- [ ] Given 10 renders, when I time them from worker logs, then the median and maximum are recorded and the :10 Kindle slot is confirmed or adjusted.

---

## Dashboard Liquid template with a CI screenshot

**GitHub issue**: not yet published

**Blocked by**: Spike: confirm Terminus extension behaviour and measure render time

**User stories**: 3, 4, 5

### What to build

The Liquid template for the agreed single screen (rail by direction, trams, buses, weather strip) at
1448x1072, and a CI `template` job that renders it from the contract fixtures with python-liquid and Playwright,
quantises to 16 greys, attaches the PNG and fails on errors or overflow.

### Acceptance criteria

- [ ] Given the normal fixture, when the template job runs, then a 1448x1072 16-grey PNG is attached to the run.
- [ ] Given a fixture where every board failed, when rendered, then each board says unavailable and nothing is blank.
- [ ] Given stale weather, when rendered, then the strip shows it is stale.
- [ ] Given a maximum-length board fixture, when rendered, then no element overflows; and a deliberately oversized fixture fails the job.
- [ ] Given a Liquid syntax error, when the template job runs, then it fails.

---

## provision command and post-deploy smoke check

**GitHub issue**: not yet published

**Blocked by**: Dashboard Liquid template with a CI screenshot

**User stories**: 6, 7, 8, 9

### What to build

`dashboard-feed provision`: an idempotent TerminusClient that creates or updates the extension (with
the template and every-minute schedule), the screen, the "Home" playlist and the Kindle's assignment, and writes
the config's sleep window and refresh rate to the device. Also `scripts/smoke-check.sh` and README deploy steps.

### Acceptance criteria

- [ ] Given an empty Terminus (faked), when provision runs, then it creates the extension, schedule, screen, Home playlist and assignment, and sets sleep_start_at 00:30, sleep_stop_at 06:30 and refresh_rate.
- [ ] Given everything already exists, when provision runs again, then it updates in place and creates nothing new.
- [ ] Given the sleep window changes in config.yml, when provision runs, then only the device's sleep settings change.
- [ ] Given Terminus is unreachable or the login is wrong, when provision runs, then it exits non-zero with a message saying which.
- [ ] Given a deploy on the Pi, when I run provision and then smoke-check.sh, then /health answers, the screen updated within 2 minutes, and the Kindle shows the live screen.

---
