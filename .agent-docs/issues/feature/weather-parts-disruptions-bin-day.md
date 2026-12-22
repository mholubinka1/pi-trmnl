> Work complete — PR ready to merge.
>
> #73 done in #78, #75 done in #79, #74 done in #80, #76 done in #81. #77 done in #82, one PR each.

# Issues: feature/weather-parts-disruptions-bin-day

## Weather by part of the day, and a rule above Upcoming

**GitHub issue**: #73

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 6, 7, 20

### What to build

The feed sends `weather.parts` in place of `weather.hours`. Today is made of the current part of the day and up to
the next two. It never runs past the Overnight that ends today's day. Each part carries its high, its highest rain
chance and its worst conditions over its remaining hours. The template shows one Today row per part. The Upcoming
heading gets the same rule as Today's, and the Upcoming rows are shorter. The dashboard schema follows the change.

### Acceptance criteria

- [x] Given the forecast at 08:00, when the dashboard is requested, then `weather.parts` lists Morning, Afternoon and Evening.
- [x] Given the forecast at 13:00, when the dashboard is requested, then `weather.parts` lists Afternoon, Evening and Overnight.
- [x] Given the forecast at 19:00, when the dashboard is requested, then `weather.parts` lists Evening and Overnight.
- [x] Given the forecast at 02:00, when the dashboard is requested, then `weather.parts` lists only Overnight.
- [x] Given a part whose hours forecast 12°, 15° and 14°, rain chances of 10%, 60% and 40%, and cloudy then showers, when the dashboard is requested, then that part shows a high of 15°, 60% and Showers.
- [x] Given a part already under way, when the dashboard is requested, then its figures cover only the hours from now on.
- [x] Given 23:30 in summer time, when the dashboard is requested, then Overnight runs to 06:00 on the next local date.
- [x] Given a stale forecast with no hours left in a part, when the dashboard is requested, then that part is left out.
- [x] Given a dashboard document with parts and days, when the screen is rendered, then Today shows one row per part with its name, high, rain chance and conditions, and its heading keeps today's high, low and rain chance.
- [x] Given a dashboard document with upcoming days, when the screen is rendered, then the Upcoming heading has the same rule above it as Today's and its rows are shorter than before.
- [x] Given the fullest weather column, when the screen is rendered in the browser, then nothing overflows.

---

## UV, air quality and pollen in the header

**GitHub issue**: #74

**Blocked by**: None

**User stories**: 8, 9, 10, 20

### What to build

- **UV:** the forecast call also asks for today's highest UV index.
- **Air quality and pollen:** one extra call to Open-Meteo's air-quality API, in the same weather round, gives the
  European AQI band and the highest pollen type with its level. Pollen is shown only in season.
- **Schema:** `weather` gains `uv_index`, `air_quality` and `pollen`.
- **Header:** a smaller line under the weather line shows the three.
- **Failure:** when the air-quality call fails, it does not affect the forecast.

### Acceptance criteria

- [x] Given today's highest UV index forecast is 3.4, when the dashboard is requested, then `weather.uv_index` is 3 and the header shows "UV 3".
- [x] Given a European AQI of 45, when the dashboard is requested, then the air quality is "Moderate" and the header shows it.
- [x] Given grass pollen is the highest type and at a High level, when the dashboard is requested, then the header shows "Pollen High (grass)".
- [x] Given every pollen type is zero or absent, when the dashboard is requested, then `weather.pollen` is null and the header shows no pollen.
- [x] Given the air-quality call fails, when the dashboard is requested, then air quality and pollen are null while the forecast and UV still show.
- [x] Given the fullest header, when the screen is rendered in the browser, then nothing overflows.

---

## TfL line status and disruptions for trams and London Overground

**GitHub issue**: #75

**Blocked by**: None

**User stories**: 11, 12, 13, 14, 15, 20

### What to build

The feed calls TfL's line status for each tram stop and each London Overground station, covering today through the
next 14 days. It learns each station's TfL stop and lines once.

- **What applies to a card:** a disruption applies when it lists the card's stop, or when it closes the whole line.
- **Title:** the line status valid now shows in the rail or tram card's title, inverted.
- **Disruptions section:** a new section below Upcoming lists each card's next disruption with its days and summary.
- **Call budget:** status calls happen at most every 15 minutes and never in the Quiet window.
- **Schema:** gains `line_status` on rail boards and tram entries, and a top-level `disruptions`.

### Acceptance criteria

- [x] Given a tram stop listed in a current TfL disruption, when the dashboard is requested, then its title shows TfL's status inverted.
- [x] Given only Good Service on a card's lines, when the dashboard is requested, then its title has no status badge.
- [x] Given a disruption on the line that lists other stops only, when the dashboard is requested, then it is not shown; and given one that lists no stops, then it is shown.
- [x] Given two disruptions that apply to one card, when the dashboard is requested, then the Disruptions section shows the earliest.
- [x] Given Fernhill is served by London Overground and has a part closure now, when the dashboard is requested, then every Fernhill direction's title reads "Fernhill [Part closure] to Ashby".
- [x] Given a rail board with no London Overground services, when the dashboard is requested, then no TfL line status call is made for it.
- [x] Given the TfL line status call fails, when the dashboard is requested, then those cards show no status or disruption and their departures are unaffected.
- [x] Given two requests within 15 minutes, when the dashboard is requested, then one line status call is made; and in the Quiet window none is made.
- [x] Given no known disruptions, when the screen is rendered, then the Disruptions section says "No known disruptions".
- [x] Given the fullest Disruptions section, when the screen is rendered in the browser, then nothing overflows.

---

## National Rail status and disruptions, matched to each station's own trains

**GitHub issue**: #76

**Blocked by**: #75

**User stories**: 14, 16, 17

### What to build

Two optional keys unlock two National Rail sources, each called every 15 minutes: `rail.disruptions_api_key` for
current disruption, looked up by station code, and `rail.kb_api_key` for planned work from the Knowledgebase. Planned
work is matched to a station by its own trains, as ADR 0004 describes.

- **Title:** "Disruption" for an unplanned incident, and "Engineering works" for planned work at the station under way.
- **Disruptions section:** the card's next incident at the station, or the next one further along when there is none.

### Research (2026-12-22)

- **Knowledgebase.** `GET https://api1.raildata.org.uk/1010-knowlegebase-incidents-xml-feed1_0/incidents.xml` (the
  spelling is theirs), header `x-apikey`. It answers `text/xml` that arrived gzipped without being asked, about 3 MB
  unpacked. Start and end times are in the `com:` namespace, and the end can be missing. `ClearedIncident` can be
  `false`.
- **Disruptions API.** `GET https://api1.raildata.org.uk/1010-disruptions-experience-api-12_1/stations/disruptions/incidents`
  with `crsCode=AAA,BBB`, header `x-apikey`. It answers JSON, one entry per station, with `isPlanned`, `status`,
  `affectedOperators`, `affectedRoutes` and `startDateTime`.
- **Rollout.** The running image refuses unknown `rail` fields, and today's Setup drops them. Merge, deploy the image,
  then add the keys on the Pi.

### Acceptance criteria

Settings

- [x] Given a `config.yml` with either or both new keys, when the feed starts, then the config loads.
- [x] Given a `config.yml` with both new keys, when Setup rewrites it, then both are kept.
- [x] Given the README and `config.yml.template`, when the owner reads them, then both keys are documented as optional.
- [x] Given one key is missing, when the dashboard is requested, then its source is not called and the other still works.
- [x] Given both keys, when the feed runs, then neither appears in its logs.

Current disruption

- [x] Given an active unplanned incident listed for Fernhill, when the dashboard is requested, then Fernhill's title shows "Disruption" and the Disruptions section shows it with its days and summary, and `dashboard.json` has its route text.
- [x] Given an incident that affects only London Overground, when the dashboard is requested, then neither National Rail source adds it.

Planned work at the station

- [x] Given planned work next week that names Fernhill, when the dashboard is requested, then the Disruptions section shows it with its days and summary, and `dashboard.json` has its route text.
- [x] Given planned work between two stops linked by one train through Fernhill, when Fernhill is not named, then it is shown for Fernhill.
- [x] Given planned work between two stops that Fernhill's trains reach only on separate trains, when the dashboard is requested, then it is not shown for Fernhill.
- [x] Given planned work that names Fernhill only in bus directions, when the dashboard is requested, then it is not shown for Fernhill.
- [x] Given planned work that names only Ashby, when the dashboard is requested, then the card for Ash does not show it.
- [x] Given planned work by a train company that does not serve Fernhill, when the dashboard is requested, then it is not shown for Fernhill.
- [x] Given planned work at Fernhill under way now, when the dashboard is requested, then Fernhill's title shows "Engineering works".
- [x] Given a cleared or cancelled incident, when the dashboard is requested, then it is not shown.

Planned work further along

- [x] Given planned work between two later stops of one Fernhill train, however far away, when nothing affects Fernhill itself, then the Disruptions section shows it and the title does not change.
- [x] Given earlier work further along and later work at Fernhill, when the dashboard is requested, then the work at Fernhill is shown.
- [x] Given an unplanned incident at Fernhill and planned work there that began earlier, when the dashboard is requested, then the unplanned incident is shown.

Failures

- [x] Given a gzipped Knowledgebase answer with no encoding header, when the dashboard is requested, then it is read.
- [x] Given either National Rail call fails, when the dashboard is requested, then every other source is unaffected.
- [x] Given no trains are listed during a closure, when Fernhill's trains were seen earlier, then planned work is still matched.

---

## Bin day in the header

**GitHub issue**: #77

**Blocked by**: None

**User stories**: 18, 19

### What to build

An optional `bins.url` points at the bin reminder's JSON.

- **Fetching:** the feed fetches it hourly and keeps the last good answer until its date passes.
- **Schema:** the dashboard gains a top-level `bins` field.
- **Header:** shows `Bins <Ddd>: <bin> · <bin>` with the bin names shortened.
- **Not in this issue:** the bin reminder's endpoint is built in its own repo.

### Acceptance criteria

- [x] Given the bin reminder answers a next collection on 2026-12-17 of Mixed Recycling and Food Waste, when the screen is rendered, then the header shows "Bins Thu: Recycling · Food".
- [x] Given the bin reminder is unreachable and has never answered, when the dashboard is requested, then no bin day is shown.
- [x] Given an earlier answer and the bin reminder now unreachable, when the dashboard is requested, then that bin day is kept until its date passes and then dropped.
- [x] Given no `bins` block, when the feed runs, then no bin reminder call is made.
- [x] Given a `bins.url` with a user or password in it, when the config is loaded, then it is refused.
- [x] Given two requests within an hour, when the dashboard is requested, then one bin reminder call is made.
- [x] Given a collection 7 or more days away, when the screen is rendered, then the header gives its date as well, as in "Bins Tue 29 Dec: Paper · Refuse · Food".
- [x] Given the council's own names, when the dashboard is requested, then they are Recycling, Paper, Refuse, Food and Garden, and a name it does not know is given in full.
- [x] Given an earlier answer, when the bin reminder answers 503 or something unreadable, then that bin day is kept.
- [x] Given an earlier bin day, when the bin reminder answers with no next collection, then no bin day is shown.
- [x] Given a failed call, when the dashboard is requested 10 minutes later, then the bin reminder is asked again.
- [x] Given the quiet window, when the dashboard is requested, then no bin reminder call is made.
- [x] Given the bin reminder fails or is slow, when the dashboard is requested, then every other source is unaffected and the wait is at most 5 seconds.
- [x] Given the widest weather and the longest date, when bin day does not fit, then it alone is cut short, ending in "…".
- [x] Given a config.yml with a `bins` block, when Setup rewrites it, then the block is kept.

---
