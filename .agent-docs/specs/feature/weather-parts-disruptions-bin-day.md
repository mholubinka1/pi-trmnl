# Weather by part of the day, line status and disruptions, air and pollen, and bin day

> The sleep window, the Quiet window and the `asleep` flag described here have since been removed: see the spec
> `feature/remove-sleep-window.md`.

## Problem Statement

The Kindle's weather column is busy and short-sighted. Today lists the next six hours one by one, when the owner
wants the shape of the rest of the day. Below Upcoming there is unused space, and Upcoming has no rule above it,
unlike Today. The screen also cannot say when a train or tram line is disrupted, whether now or in the coming days.
Bin day, UV, air quality and pollen all have to be looked up somewhere else.

## Solution

- **Today:** weather by **Part of the day** (Morning, Afternoon, Evening, Overnight). Each part shows its highest
  temperature, its highest rain chance and its worst conditions.
- **Upcoming:** a rule above it like Today's, and shorter rows.
- **Header weather:** a second line under the weather line shows UV, air quality and, in season, pollen.
- **Header bin day:** the next collection and its bins, from the bin reminder.
- **Card titles:** each rail and tram card shows its **Line status** only when its service is disrupted.
- **Disruptions section:** a new section below Upcoming lists each rail and tram card's **Next disruption**, with
  its days and summary.

Delivered as five slices, one PR each, cheapest first.

## User Stories

1. As the owner, I want Today to show the weather by part of the day, so that I see the pattern of the rest of the
   day at a glance instead of six hourly rows.
2. As the owner, I want Today to start with the part of the day I am in and show up to the next two, so that it
   always covers what is left of today:
   - at 08:00: Morning, Afternoon, Evening
   - at 13:00: Afternoon, Evening, Overnight
   - at 19:00: Evening, Overnight
   - at 02:00: Overnight
3. As the owner, I want Today never to show tomorrow's Morning, so that Today means today. Overnight (00–06) is the
   night that ends today's day.
4. As the owner, I want each part to show its highest temperature, highest rain chance and worst conditions over its
   remaining hours, so that I can plan for the worst of it.
5. As the owner, I want the Today heading to keep today's high, low and rain chance, so that the day's summary stays
   in one place.
6. As the owner, I want a rule above Upcoming like the one above Today, so that the two sections read as separate.
7. As the owner, I want shorter Upcoming rows, so that the freed space holds disruptions.
8. As the owner, I want today's highest UV index in the header, so that I know whether I need sun cream.
9. As the owner, I want the air quality band in the header, so that I know when the air is poor.
10. As the owner, I want the highest pollen type and its level in the header, shown only in season, so that hay
    fever days are flagged and nothing shows the rest of the year.
11. As the owner, I want a rail or tram card's title to show its line status when the service is disrupted, inverted
    like "Delayed", so that a disruption stands out. An example title is "Fernhill [Minor delays] to Ashby Road".
12. As the owner, I want normal service to show nothing in the title, so that titles stay clean.
13. As the owner, I want the bus card left out of line status, so that the bus panel stays as it is.
14. As the owner, I want a Disruptions section below Upcoming that lists each rail and tram card's next disruption,
    current or planned, with its days and summary, so that I know about closures before I travel.
15. As the owner, I want tram and London Overground disruptions from TfL, kept only when they list my stop or close
    the whole line, so that a closure elsewhere on the line is not shown as mine.
16. As the owner, I want National Rail disruptions from National Rail's own feeds, about my station's own routes
    rather than a whole train company, so that I know what affects my trains.
17. As the owner, I want a National Rail card's title to say "Disruption" or "Engineering works" while a
    National Rail incident at its station is under way, so that unplanned and planned problems read
    differently.
18. As the owner, I want the header to show bin day as "Bins Thu: Recycling · Food", so that I put the right bins out.
19. As the owner, I want bin day left out of the header until the bin reminder has answered, and its last answer kept
    only until that date passes, so that a failure never shows a day that has gone.
20. As the owner, I want the header and the right column checked for overflow in CI, so that the extra content never
    spills off the screen.

## Implementation Decisions

### Slice 1: weather by part of the day, and the Upcoming rule

- **What the feed sends.** The weather module's `render_weather` builds `weather.parts` in place of `weather.hours`.
  It uses the hourly Open-Meteo data the forecast already holds, which covers at least two days and so runs past
  midnight. Each part is an object `{name, start, end, high_c, rain_pct, icon, conditions}`:
  - `name` is one of Morning, Afternoon, Evening or Overnight.
  - `start` and `end` are local timestamps.
  - `high_c` is the highest hourly temperature over the part's remaining hours, from the render time on.
  - `rain_pct` is the highest hourly rain chance, or null when every hour lacks one.
  - `icon` and `conditions` come from the highest WMO weather code among those hours, which counts as the worst.
- **Which parts.** Today covers the current part and the next two, but stops at the end of the Overnight that follows
  today's Evening. Between 00:00 and 06:00, the current part is that night's Overnight and nothing follows it.
- **When fewer parts show.** A part with no hourly data left, as happens when the forecast is stale, is left out.
  `rain_stops_at` is unchanged.
- **Schema.** `weather.hours` is replaced by `weather.parts` (maxItems 3). The schema change is breaking, but only
  this repo's template reads it.
- **Template.**
  - The Today rows show the part name, its high, its rain chance and its conditions.
  - The right column's titles after the first get a 2px black top rule, so the Upcoming heading has one.
  - Upcoming rows shrink from 80px to the 40px the hour rows used.

### Slice 2: UV, air quality and pollen in the header

- **Where the values come from.**
  - **UV:** the forecast call also asks Open-Meteo for daily `uv_index_max`. The header shows today's value, rounded.
  - **Air quality and pollen:** one extra call to Open-Meteo's air-quality API, made in the same weather round with
    the same TTL. The call asks for the current `european_aqi` and the six pollen types.
- **Where the header shows them.** On a second, smaller line under the weather line, as "UV 3 · Air Moderate ·
  Pollen High (grass)". One line with everything would cut the date short. The weather line shrinks from 28px
  to 26px, so that the fullest header fits.
- **Air quality.** The European AQI is banded as Good, Fair, Moderate, Poor, Very poor or Extremely poor. Where two
  bands meet, the better one applies, so 20 is Good.
- **Pollen.**
  - The header names the type with the highest level, banded Low, Moderate, High or Very high.
  - The bands come from per-type grain thresholds that the weather module holds as a table. Open-Meteo publishes none:
    grass and birch use UK levels (University of Worcester), and the rest use MeteoSwiss's, with olive borrowing
    alder's. MeteoSwiss's levels are for daily means, while the call gives the current value.
  - When two types share the highest level, the one with more grains is named.
  - Pollen is null when every type rounds to zero or is absent, which is how Open-Meteo reports it out of season and
    outside its coverage.
- **Schema.** `weather` gains `uv_index` (integer or null), `air_quality` (band or null) and `pollen` (`{type,
  level}` or null).
- **When a call fails.** A failed air-quality call leaves air quality and pollen null, rather than keeping old values,
  and does not affect the forecast. A failed forecast does not affect air quality and pollen.
- **Call budget.** The call-budget test counts the extra call.

### Slice 3: TfL line status and disruptions (trams and London Overground)

- **A new TfL module** fetches `/Line/{ids}/Status/{today}/to/{today+15}` with `detail=true` (TfL leaves the
  end day out), using the existing TfL app key.
- **Which TfL lines each card uses.**
  - A **tram card** uses the tram line, and its stop's NaPTAN id is already configured.
  - A **rail card** counts as on a TfL line when its departures include London Overground services. Its TfL stop id
    and its TfL lines come from a one-off StopPoint lookup of the station, learned and kept like Stop identity.
- **Which disruptions apply to a card.** A disruption applies when its affected stops include the card's stop, or
  when it lists no stops and so affects the whole line.
- **Line status.** This is the TfL status description of a disruption valid now, such as "Minor delays" or "Part
  closure". "Good service" counts as none.
- **When the calls run.** Line status calls run once per **Refresh** round, but only every 15 minutes, using a TTL
  like the weather's. They stay inside the **Quiet window** rule.
- **Schema.**
  - A rail board and a tram entry each gain `line_status`, a string or null. For rail it is per station, so all of a
    board's directions share it.
  - A new top-level `disruptions` array holds at most one entry per rail board and per tram stop: `{station, line,
    from, to, summary}`.
    - `station` is the card's station or stop name.
    - `line` is the TfL line name, or the route text for National Rail.
    - `from` and `to` are local service days: a period ending by 04:30 ends on the day before, since TfL
      closes a day's service at 01:29 or 04:30 the next morning.
    - `summary` is the TfL reason trimmed of its leading "LINE NAME:" prefix, or a National Rail incident's
      summary.
  - The entry is the earliest TfL disruption that applies. Slice 4 says how National Rail's incidents are ordered with
    it.
- **Template.**
  - The rail title shows the station, an inverted status badge when `line_status` is set, then "to" and the
    destination.
  - The tram title shows the stop name, then the same badge.
  - The Disruptions section sits below Upcoming and shows a title, then one row per entry: station, days and summary,
    with the summary cut to the row. `line` is not shown: most route texts are too long to fit beside the station,
    and most summaries say where the work is.
  - With no entries, the section says "No known disruptions".

### Slice 4: National Rail status and disruptions

- **Config.** `rail` gains two optional SecretStr keys, `disruptions_api_key` and `kb_api_key`. Each unlocks its own
  source, and nothing is called without its key.
- **Current disruption.** One call to the Disruptions API's `/stations/disruptions/incidents`, with every National Rail
  card's station code in `crsCode`, separated by commas. Unplanned, active incidents apply to the stations listed.
- **Planned work.** Knowledgebase Incidents is XML, parsed with the hardened parser the repo already uses for NaPTAN.
  The answer can arrive as gzip even when it was not asked for. Cleared incidents, and those whose summary starts
  "CANCELLED", are dropped. The rest are matched as ADR 0004 describes, at the station or further along.
- **What the feed learns.** Each departure board adds its trains' origins and later stops, by train company, to what is
  known about the station.
- **Line.** `line` is the incident's routes-affected text, cleaned of HTML.
- **Line status.** An unplanned incident gives "Disruption", and planned work at the station under way now gives
  "Engineering works". Planned work further along does not change the title.
- **Disruptions.** National Rail's entry for a card is its earliest unplanned incident at the station, or failing that
  its earliest planned work there, so that work lasting months does not hide what is wrong today. The card shows that
  or TfL's disruption, whichever starts on the earlier day; if they start on the same day, the one that gave the
  title. Work further along is shown only when there is nothing at the station.
- **London Overground.** Incidents that affect only London Overground are skipped, because TfL covers them.
- **When the calls run.** Both use the same 15-minute TTL as slice 3, and one failing does not affect the other.

### Slice 5: bin day

- **Config.** `config.yml` gains an optional `bins` block holding `url`, an http(s) URL validated like the Terminus
  url.
- **A new bins module** fetches the bin reminder's JSON:

  ```json
  {"fetched_at": "<timestamp>", "next": {"date": "YYYY-MM-DD", "bins": ["Mixed Recycling (Cans, Plastics & Glass)", "Food Waste"]}}
  ```

  - It runs every hour, or 10 minutes after a failed call, with a 5-second deadline and never in the quiet window.
  - It keeps the last good answer through failures, and drops it once its `next.date` is past. An answer whose `next`
    is null clears it.
  - Known limit: for up to a day after a collection, until the council's page is read again, the bin reminder can leave
    out a bin whose new date it has not seen. The header shows the list as given.
- **Schema.** A new top-level `bins` field: `{date, bins}` or null.
- **Header.** The header shows `Bins <Ddd>: <bin> · <bin>`, with bin names shortened by a fixed table, so "Mixed
  Recycling" becomes "Recycling". A trailing part in brackets is ignored when looking a name up. An unknown name is
  given in full. From 7 days away the date is added, as in "Bins Tue 29 Dec: Paper". It is on its own line under the
  date, and is the only thing cut short when the header is full. The header leaves bin day out when `bins` is null.
- **Not in this repo.** The bin reminder's endpoint is built in the bromley-bin-reminder repo (ADR 0005).

### Across slices

- The feed module wires each new source into its round. Every new field goes into the dashboard schema, and the CI
  "Render Template" job's fixtures cover them.
- The README and the `config.yml` template document `rail.disruptions_api_key`, `rail.kb_api_key` and `bins.url`.
  Setup keeps all three.

## Testing Decisions

- **What a test checks.** Tests check what the owner sees, never helpers. There are two seams:
  - **The feed's `/dashboard.json`.** A `Feed` with a settable clock and a fake transport that answers Open-Meteo, the
    air-quality API, TfL line status, the two National Rail feeds and the bin reminder. Every document is validated against the
    dashboard schema. Prior art: `test_weather.py`, `test_stop_arrivals.py`, `test_call_budget.py`.
  - **The screen.** The template is rendered from a dashboard document (prior art: `test_dashboard_screen.py`). The
    browser overflow and screenshot checks in `test_dashboard_screenshot.py` cover the header and the right column at
    their fullest.
  - Config is checked through `get_settings` (prior art: `test_config.py`).
- **Part of the day.** Scenarios at the times listed in story 2, plus the boundary hours 06:00, 12:00, 18:00 and
  00:00. Add a case near midnight in summer time, where the local and UTC dates differ (Criteria gist). Add a stale
  forecast with too few hours left.
- **Disruptions.**
  - A disruption elsewhere on the line is not shown; a whole-line closure is.
  - The earliest of several applies, except that an unplanned National Rail incident comes before its planned work.
  - Each source fails without affecting the other.
- **National Rail.** Name matching on whole words, so a station whose name is part of another is not matched. Work
  between two stops is matched only when one train through the station links them, having started at or beyond one of
  them, or when trains leave the station for each of them in opposite directions and one of those trains started at a
  later stop of the other. Planned and unplanned incidents give different titles. A missing key makes no call.
- **Bins.**
  - A bin reminder that has never answered leaves bin day out; one that stops answering leaves the last bin day until
    its date passes.
  - A past date is dropped.
  - Bin names are shortened.
- **Fixtures.** Every fixture uses made-up station names, stop ids and routes, because the repo is public. Fixtures
  are trimmed from real answers, with the names replaced.

## Out of Scope

- The bin reminder's JSON endpoint, built in the bromley-bin-reminder repo.
- Line status or disruptions for bus routes.
- The calendar (#19, #20) and the Kindle's fetch time (#18).
- Subscribing to both National Rail feeds on Rail Data Marketplace and putting their keys on the Pi: the owner does
  this.
- Real-time Knowledgebase push feeds. The feed polls.

## Further Notes

- The two disruption sources are explained in ADR 0004. Bin day crossing into the bin reminder's repo is explained
  in ADR 0005.
- TfL's line status for National Rail covers only whole train companies, and it showed "Good Service" across
  Christmas closures. That is why slice 4 exists.
- Both National Rail feeds were checked against live answers on 2026-12-22. #76 records their addresses and formats,
  and ADR 0004 records how well the matching did. Slice 4's fixtures are trimmed from those answers, with made-up names.
- Today's image refuses unknown `rail` keys, and today's Setup drops them. Slice 4 makes the config accept both new
  keys and Setup keep them. The owner adds them on the Pi only after slice 4 is deployed.
- The Today heading still shows `days[0]`. Between 00:00 and 06:00 that is the new calendar day, while the Overnight
  row belongs to the previous one. This is accepted. Upcoming starts with that same calendar day until 06:00: see
  the bugfix spec `list-current-day-in-upcoming-overnight.md`.
