# Weather in the dashboard feed

> The sleep window, the Quiet window and the `asleep` flag described here have since been removed: see the spec
> `feature/remove-sleep-window.md`.

## Problem Statement

The dashboard's calendar strip should show the weather for today and the coming days. The feed has no weather
yet, and the `weather` key in `/dashboard.json` is always null.

## Solution

dashboard-feed fetches an Open-Meteo forecast for the configured location (rounded to 2 decimals, no key
needed) at most every 10 minutes and adds it to `/dashboard.json`. If the fetch fails, the feed keeps showing
the last good forecast, marked as stale.

## User Stories

1. As a household member, I want the current temperature and conditions, so that I know what to wear.
2. As a household member, I want each day's high, low, chance of rain and conditions for the days the calendar
   strip shows, so that I can plan the week.
3. As the operator, I want latitude and longitude in the `weather` block of `config.yml`, rejected unless
   rounded to 2 decimals, so that the location stays coarse.
4. As the operator, I want at most one Open-Meteo call every 10 minutes and none in the quiet window, so that
   usage stays around 100 calls a day.
5. As a household member, I want a failed weather fetch to keep the last forecast, flagged stale, and leave
   transport untouched, so that one outage doesn't blank the strip.
6. As the template author, I want weather conditions given as a small fixed set of icon names mapped from WMO
   weather codes, so that the template needs no code table.

## Implementation Decisions

- **weather source module**: same shape as tfl and rail (it takes the shared client and returns a board or a
  `SourceError`), calling the Open-Meteo `/v1/forecast` endpoint with `current` and `daily` variables and
  `timezone` from the config.
- **Cache**: the per-source cache from feature/transport-feed, with a 10-minute TTL and stale-on-error
  (`stale: true`, last `fetched_at` kept).
- **Config**: the `weather` block (`latitude`, `longitude`, `days`) becomes required. A validator rejects more
  than 2 decimal places.
- **Contract**: `weather` in `dashboard.schema.json` changes from reserved/null to `{status, current{temp_c,
  icon}, days[{date, high_c, low_c, rain_pct, icon}], fetched_at, stale}`. `status` is `available` or
  `unavailable`, as on the rail boards and bus stops: unavailable, with `current` null and `days` empty, until the
  first fetch succeeds. Temperatures are whole degrees.
- **Icons**: a closed enum of `clear`, `clear_night`, `partly_cloudy`, `cloudy`, `fog`, `drizzle`, `rain`, `snow`
  and `thunder`, mapped from the WMO codes Open-Meteo documents. `clear_night` is used for the current conditions
  only, from Open-Meteo's `is_day`.
- **Days**: `weather.days` is 1 to 7.

## Testing Decisions

- The same seam as the transport feed: `/dashboard.json` with an injected Clock and a MockTransport serving a
  recorded Open-Meteo response.
- Scenarios: a normal forecast, a WMO code mapping to each icon, a call made only once in a 10-minute window,
  failure after a success (stale), failure with no prior success (`weather` unavailable, transport intact),
  and no call in the quiet window. Config validation rejects 3-decimal coordinates.

## Out of Scope

- Hourly forecasts, weather alerts, or any paid weather source.
- How weather looks on screen (feature/dashboard-screen).

## Further Notes

- Blocked by: feature/transport-feed.
