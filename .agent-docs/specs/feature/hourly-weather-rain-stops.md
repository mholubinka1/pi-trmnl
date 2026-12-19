# Hourly weather, a rain-stops hint and finer condition words

## Problem Statement

The agreed screen mockup shows the next few hours of weather in the sidebar, a "rain stops ~HH:MM" hint in the
header, and conditions worded finely ("Light rain", "Heavy showers"). The dashboard-feed's `/dashboard.json` has no
hourly data and words conditions only by the coarse `icon` enum, so the screen from #16 shows the current
temperature, today's high and low, and the forecast days, with words such as "Rain" or "Partly cloudy".

## Solution

The feed asks Open-Meteo for hourly temperature, chance of rain and weather code alongside what it already
fetches. `/dashboard.json` carries the next 6 hourly slots, the time rain stops when it is wet now, and condition
words for the current conditions, each day and each hour. The screen lists the 6 hours above the days, words every
condition finely, and adds "rain stops ~HH:MM" to the header.

## User Stories

1. As a household member glancing at the screen, I want the next 6 hours' time, temperature, chance of rain and
   conditions listed above the days, so that I can see whether the evening ahead is dry.
2. As a household member, I want the header to say "rain stops ~HH:MM" when it is raining now and an hour later
   today is forecast dry, so that I know how long to wait before going out.
3. As a household member, I want conditions worded as finely as the forecast allows ("Light rain", "Heavy
   showers", "Thunder, hail"), so that "rain" says how much.
4. As a household member looking at a stale forecast, I want hours that have already passed, and a rain-stops time
   already past, left off, so that the screen never shows the past as a forecast.
5. As the owner, I want a forecast reply missing its hourly block to mark the weather unavailable, as a missing
   daily block does, so that the screen never shows a half-parsed forecast.
6. As the owner, I want the schema to describe the hours, the rain-stops time and the condition words, so that the
   template and the CI screenshot are checked against the same contract.
7. As the owner, I want the maximum fixture (7 days, 6 hours, the longest condition words, a rain-stops hint) to
   fit the screen in the CI screenshot, so that a real forecast never overflows on the Kindle.

## Implementation Decisions

- **weather module.** The Open-Meteo request adds `hourly=temperature_2m,precipitation_probability,weather_code`,
  and asks for at least 2 forecast days so the next 6 hours can run past midnight; the days are trimmed back to the
  configured count.
  The parsed forecast keeps every hourly slot with its time made timezone-aware in the configured timezone (Open-Meteo
  returns local times without an offset when given `timezone`), its rounded temperature, its chance of rain (through
  the existing percentage check, null when absent) and its WMO code. A reply without `hourly`, or with mismatched
  hourly lists, raises inside the existing boundary and leaves the forecast unavailable.
- **Condition words.** A WMO-code-to-words map sits beside the icon map and covers the same codes, each label short
  enough for the sidebar and header (about 14 characters at most), for example 61 "Light rain", 63 "Rain",
  65 "Heavy rain", 80 "Light showers", 82 "Heavy showers", 95 "Thunder", 96/99 "Thunder, hail". A code with an icon
  but no words, or the reverse, is a defect a test catches.
- **Rendering per document, not per fetch.** `render_weather` gains `now`. From the stored forecast it emits:
  - `hours`: the first 6 slots whose time is after `now`, so a stale forecast trims itself and may show fewer.
  - `rain_stops_at`: when the forecast's current WMO code is wet (drizzle, rain or thunder; snow is not), the first
    slot after the forecast's fetch time, on the fetch's local date, whose code is not wet. It belongs to the
    forecast, not the render: once it has passed, the rain is forecast to have stopped, so it is null rather than
    moving on to a later dry hour. Null too when no such slot exists that day.
  The feed passes the clock's `now` it already uses for `generated_at`.
- **Schema (additive).** `weather.hours[]`, each `time` (ISO 8601 local datetime with offset), `temp_c` (integer),
  `rain_pct` (integer 0–100 or null) and `conditions` (string); `weather.rain_stops_at` (ISO datetime or null);
  `conditions` (string) beside `icon` on `current` and each day. All new properties are required; an unavailable
  forecast has `hours: []` and `rain_stops_at: null`.
- **Template.** The header shows `current.conditions` in place of the humanised icon, then " · rain stops ~HH:MM"
  when `rain_stops_at` is set. The sidebar lists the hours in 40px rows (time, temperature, rain %, conditions)
  above the day rows; day rows show `conditions` in place of the humanised icon. The template still works out no
  times of its own: it slices the feed's ISO strings.
- **Fixtures.** The screen fixtures gain the new fields; the maximum fixture carries 7 days, 6 hours, the longest
  condition words and a rain-stops time.

## Testing Decisions

- Test external behaviour through two existing seams, never the private helpers:
  - **Feed document** (prior art: `test_weather.py`): a `Feed` with a `FixedClock` and a `MockTransport` Open-Meteo
    reply; assert on the rendered document and validate it against the schema. Covers hourly parsing, trimming to 6
    after `now`, the rain-stops rule (wet now and dry later today; dry now; wet all day; dry only after midnight;
    stale with the stop time passed), the condition words for every code, and a reply missing `hourly`.
  - **Screen** (prior art: `test_dashboard_screen.py`, `test_dashboard_screenshot.py`): `screen.render()` text
    assertions for the hourly rows, the hint and the finer words; the browser test shows the maximum fixture fits.

## Out of Scope

- A snow-stops hint, or any hint other than rain stopping.
- Saying "rain all day" when no hour today is dry.
- Calendar ("Coming up") work.
- Weather icons as pictures.

## Further Notes

- Follow-up to the dashboard-screen spec's "Not in this slice" (issue #65).
- Glossary: **Rain stops** in `.agent-docs/context.md`.
