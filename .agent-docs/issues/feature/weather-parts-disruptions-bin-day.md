> #73 done in #78, #75 done in #79, #74 done in #80. #76 and #77 still to do, one PR each.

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

## National Rail line status and disruptions from the Knowledgebase

**GitHub issue**: #76

**Blocked by**: #75

**User stories**: 14, 16, 17

### What to build

`rail.kb_api_key` (optional) unlocks the Knowledgebase Incidents call on Rail Data Marketplace, every 15 minutes.

- **Which incidents apply:** an incident naming a National Rail card's station, as whole words, applies to that card.
- **Title:** while the incident is under way, the card's title says "Engineering works" if the incident is planned,
  and "Disruption" otherwise.
- **Disruptions section:** the card's next incident joins the section, with its route text as the line.
- **Before building:** the owner subscribes on Rail Data Marketplace. The first step fetches one live answer to
  trim, anonymised, into a fixture.

### Research (2026-12-21)

- **The product.** Rail Data Marketplace lists it as "Knowledgebase Incidents data feed", by Rail Delivery Group, an
  open API. The real-time STOMP incidents feed is not on Rail Data Marketplace, and is out of scope anyway. The feed
  is specified in RSPS5050, the National Rail Enquiries Knowledgebase Data Feeds Specification, on ASSIST. National
  Rail suggests polling every 5 minutes. The 15 minutes chosen here is within that.
- **Endpoint and header.** Neither is documented publicly. Take both from the subscription's API specification on
  Rail Data Marketplace. The header is expected to be `x-apikey`, as for the Live Departure Board.
- **The fixture.** The owner fetches one live answer with the key read by `read -s`, so the key never passes through
  the agent, and saves it to the scratchpad. The agent confirms the format (XML expected), then trims it and replaces
  the names.
- **The running image refuses the key.** `Rail` in `config.py` forbids unknown fields, so a `rail.kb_api_key` added
  to the Pi's config before this slice ships stops the feed from starting. Setup copies only `tfl.app_key` and
  `rail.api_key` (`setup/_keys.py`), so a rewrite would drop it. Rollout order: merge, deploy the image, then add the
  key on the Pi.
- **An alternative to check.** Rail Data Marketplace also offers a National Rail Disruptions API, which appears to be
  organised by station. If its product page confirms that, raise it before building: it could replace matching
  station names in free text, and ADR 0004 would need revisiting.

### Acceptance criteria

- [ ] Given a `config.yml` with `rail.kb_api_key`, when the feed starts, then the config loads.
- [ ] Given a `config.yml` with `rail.kb_api_key`, when Setup rewrites it, then the key is kept.
- [ ] Given the README and `config.yml.template`, when the owner reads them, then `rail.kb_api_key` is documented as optional.
- [ ] Given no `rail.kb_api_key`, when the dashboard is requested, then no Knowledgebase call is made and National Rail cards show no status.
- [ ] Given an unplanned incident valid now that names Fernhill, when the dashboard is requested, then Fernhill's title shows "Disruption".
- [ ] Given a planned incident valid now that names Fernhill, when the dashboard is requested, then Fernhill's title shows "Engineering works".
- [ ] Given an incident that names only "Ashby", when the dashboard is requested, then the card for Ash is not matched.
- [ ] Given a future planned incident naming Fernhill, when the dashboard is requested, then the Disruptions section shows it with its route text and dates.
- [ ] Given the Knowledgebase call fails, when the dashboard is requested, then the other sources' status and disruptions are unaffected.
- [ ] Given a `rail.kb_api_key`, when the feed runs, then the key never appears in its logs.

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

- [ ] Given the bin reminder answers a next collection on 2026-12-17 of Mixed Recycling and Food Waste, when the screen is rendered, then the header shows "Bins Thu: Recycling · Food".
- [ ] Given the bin reminder is unreachable and has never answered, when the dashboard is requested, then no bin day is shown.
- [ ] Given an earlier answer and the bin reminder now unreachable, when the dashboard is requested, then that bin day is kept until its date passes and then dropped.
- [ ] Given no `bins` block, when the feed runs, then no bin reminder call is made.
- [ ] Given a `bins.url` with a user or password in it, when the config is loaded, then it is refused.
- [ ] Given two requests within an hour, when the dashboard is requested, then one bin reminder call is made.

---
