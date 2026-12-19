> Work complete — PR ready to merge.

# Issues: feature/hourly-weather-rain-stops

## Hourly weather, a rain-stops hint and finer condition words on the screen

**GitHub issue**: #65

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 6, 7

### What to build

The feed asks Open-Meteo for hourly temperature, chance of rain and weather code. `/dashboard.json` and its schema
gain the next 6 hourly slots after now, a `rain_stops_at` time when it is wet now and an hour later today is dry,
and condition words beside the icon on the current conditions and each day. Hours and the rain-stops time are worked
out per document, so a stale forecast trims itself. The screen lists the hours above the days, words every condition
finely, and adds "rain stops ~HH:MM" to the header.

### Acceptance criteria

- [x] Given an Open-Meteo reply with hourly data, when the feed renders at 17:05, then /dashboard.json lists the 6 hourly slots from 18:00, each with temperature, chance of rain and conditions, and it validates against the schema.
- [x] Given it is raining now and 19:00 is the first dry hour today, when the feed renders, then rain_stops_at is 19:00 and the header says "rain stops ~19:00".
- [x] Given it is dry now, or every remaining hour today is wet even though tomorrow is dry, when the feed renders, then rain_stops_at is null and the header shows no hint.
- [x] Given a stale forecast whose earliest hours and rain-stops time have passed, when the feed renders, then those hours and the hint are left out.
- [x] Given each WMO code Open-Meteo documents, when it is the current, daily or hourly code, then it is worded by the conditions map (for example 61 "Light rain").
- [x] Given a reply without its hourly block, when the feed refreshes, then the weather is unavailable, with no hours and no hint.
- [x] Given hourly data, when rendered, then the sidebar lists the hours above the days with the finer words, and the maximum fixture still fits.

---
