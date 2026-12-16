# Kindle fetches at :10 every minute

## Problem Statement

The TRMNL KOReader plugin on the Kindle waits 60 s after each fetch finishes. Each fetch and redraw takes
about 3 to 5 s, so the Kindle drifts away from the :10 slot within minutes, and the screen shows data up to
about 70 s old instead of about 10 s.

## Solution

A small patch to the plugin's scheduling makes it wait until the next :10 by the server's clock, read from the
response's `Date` header, so the Kindle's own clock doesn't matter. The patch and its busted tests live in this
repo, and the patched file is copied to the Kindle by hand.

## User Stories

1. As a household member, I want the Kindle to redraw at :10 every minute without drifting, so that the screen
   is never more than about 10 s behind the feed.
2. As the operator, I want the next fetch time worked out from the server's `Date` header, so that a wrong
   Kindle clock has no effect.
3. As the operator, I want a missing or unparsable `Date` header to fall back to the plugin's normal 60 s wait,
   so that the Kindle never stops refreshing.
4. As the operator, I want a fetch that ends after :10 to aim for the next minute's :10, never an immediate
   refetch, so that a slow fetch can't cause a loop.
5. As the operator, I want the patch to leave the overnight sleep alone, so that the Kindle still sleeps from
   00:30 to 06:30 as Terminus tells it.
6. As the operator, I want the target second (10) read from a single constant at the top of the patch and
   documented next to the README's copy steps, so that it can be changed if the render time measured in
   feature/dashboard-screen requires it.

## Implementation Decisions

- **Patch layout**: `kindle/trmnl-plugin/` holds the patch as a unified diff against a pinned upstream
  plugin version, plus the extracted scheduling function as its own Lua module, so it can be tested without
  KOReader.
- **Scheduling function**: `next_delay(date_header, target_second, now_monotonic)` returns the seconds to wait.
  It is pure, with no KOReader APIs. The plugin's existing post-fetch timer calls it instead of the constant 60.
- **Install**: README steps to copy the patched plugin over USB, and to roll back by restoring the upstream
  file.

## Testing Decisions

- The seam is `next_delay`, under busted, following the plugin's existing busted specs.
- Scenarios: a fetch finishing at :04 waits 6 s; one finishing at :10.5 waits about 59.5 s; one finishing at
  :59 waits 11 s; a missing Date header gives 60; a malformed header gives 60; a Date header in a different
  timezone format is parsed correctly; a fetch during the sleep window is not rescheduled by the patch.
- On the Kindle: an hour of redraws at :10 with no drift, observed and recorded in the PR.

## Out of Scope

- Distributing the plugin, or upstreaming the patch (it may be offered upstream later as a separate step).
- Any server-side change.

## Further Notes

- Blocked by: feature/dashboard-screen (it needs the live screen and the measured render time).
- busted runs in CI as an extra job (a Lua toolchain on the runner).
- **Target second is 30, not 10.** The #15 spike measured renders ending 14–19 s after :00 (see
  feature/dashboard-screen, Spike findings). The constant from story 6 is set to 30, and the hour on the Kindle
  checks for redraws at :30 to :34. The `next_delay` unit scenarios pass the target as an argument, so their
  values stay as written.
