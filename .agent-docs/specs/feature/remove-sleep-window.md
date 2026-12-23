# Remove the sleep window

## Problem Statement

The Kindle stops refreshing for part of the night, and the feed makes no upstream calls for most of that time. Anyone who
looks at the screen then sees old times. The owner plans to have the Kindle's light go off by itself unless the screen is
tapped, so the screen must be current whenever that happens.

## Solution

The Kindle and the feed run the same way at every hour. The sleep times go from `config.yml` and from the Kindle's
settings in Terminus. Each source keeps the refresh cycle it has.

## User Stories

1. As someone tapping the screen at night, I want live departures, weather and disruptions, so that I can trust what it
   shows at any hour.
2. As the operator, I want a feed that restarts at night to fetch at once, so that the screen is not empty until morning.
3. As the operator, I want a leftover sleep setting in `config.yml` refused by name, so that I am not misled into thinking
   it still works.
4. As the operator, I want `provision` to clear the Kindle's sleep window in Terminus, so that the Kindle stops sleeping
   without a manual step.
5. As a new user, I want Setup to write a config without sleep times, so that it holds only settings that do something.
6. As the maintainer, I want the `asleep` flag gone from `dashboard.json`, so that the contract has no field that is always
   false.

## Implementation Decisions

- **Cycles are unchanged:** departures at most once a minute; weather, UV, air quality and pollen every 10 minutes; TfL line
  status and the National Rail feeds every 15 minutes; bin day every hour, or 10 minutes after a failure.
- **Config module:** `schedule` keeps only `refresh_seconds`. The sleep times, the quiet check and the loader's handling of
  unquoted clock times go, since nothing else uses a clock time. The models already refuse unknown settings, so an old
  sleep setting is refused by name with no new code.
- **Feed module:** every quiet check goes, with the placeholder round served by a feed started at night. The clock is still
  read again before the weather, line status and National Rail calls, because their cycles run from the call and not from
  the request.
- **TfL module:** arrivals past due are no longer dropped, because the next refresh always replaces them.
- **Schema:** `asleep` is removed from `dashboard.json`. The screen template does not use it.
- **Provision module:** it sends `sleep_start_at` and `sleep_stop_at` as null. Terminus keeps a value that a PATCH leaves
  out, and accepts the two being cleared together.
- **Setup:** it stops writing the sleep times.
- **Docs:** "Quiet window" leaves the glossary, README and config template. The plans for #18 and #19 lose their sleep points.
  Specs of finished work get a note that the sleep window has since been removed.

## Testing Decisions

- The feed is tested through `/dashboard.json` with a settable clock and mocked upstreams, provision against the fake
  Terminus, and the config by starting the feed and running Setup. No new seam.
- Tests that exist only for the quiet window are removed. Tests that avoided it to run at night lose that workaround.

## Out of Scope

- The Kindle's light and its response to a tap.
- Any change to how often a source is fetched, or to `refresh_seconds`.

## Further Notes

- About 1,100 more departure calls a day, on top of roughly 13,300, for the owner's window of 04:30 to 06:30.
- **Deploying:** the new image refuses a config with sleep times, and the old one refuses a config without them. Pull the new
  image, remove the two lines from the Pi's `config.yml`, recreate the container, then run `provision`.
