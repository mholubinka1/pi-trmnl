# Refuse configs with more boards than the screen holds

## Problem Statement

The screen holds at most 8 Cards (one per rail direction, two per tram stop) and 5 bus stops (see
feature/dashboard-screen, Screen layout, "Capacity"). Config validation and Setup instead cap rail stations at 4
and bus or tram stops at 6. Those caps let through configs the screen cannot show: 4 two-direction stations and
2 tram stops make 12 Cards, and 6 bus stops are one row too many. The screen overflows with no warning. The caps
also refuse configs that would fit, such as 5 one-direction stations.

## Solution

The feed refuses, at start-up, a config whose Cards number more than 8 or whose bus stops (tram stops not
counted) number more than 5. Each message gives the count, the limit and what to drop. The per-station and
per-stop caps go. Setup offers only what still fits:

- It stops listing stations once 8 Cards are used.
- With 1 Card left, it gives a picked station direction A only, and says why.
- It stops listing tram stops once fewer than 2 Cards are left.
- It stops listing bus stops once 5 are picked.
- It stops listing stops once nothing fits.

## User Stories

1. As a Pi owner, I want the feed to refuse to start when my rail directions plus tram directions come to more
   than 8 Cards, so that I fix the config instead of getting an overflowing screen.
2. As a Pi owner, I want the feed to refuse to start when I have more than 5 bus stops (tram stops not
   counted), so that the buses card never overflows.
3. As a Pi owner, I want each refusal to say how many I have, the limit, and what to drop, so that I can fix it
   without reading the spec.
4. As a Pi owner, I want any config that fits the screen accepted, however its Cards are made up (for example 8
   one-direction stations), so that the old 4-station and 6-stop caps no longer stop me.
5. As a Pi owner running Setup, I want the station list to stop once 8 Cards are used, so that I cannot pick a
   station the screen cannot show.
6. As a Pi owner running Setup, I want a station picked with only 1 Card left to get direction A only, with
   Setup saying why, so that I still get the station without overflowing.
7. As a Pi owner running Setup, I want tram stops left out of the stop list once fewer than 2 Cards are left,
   and bus stops left out once 5 are picked, with Setup saying so, so that I can still pick whichever kind
   fits.
8. As a Pi owner running Setup, I want the stop list to end when nothing more fits, so that I am not asked
   again for nothing.

## Implementation Decisions

- **config module**: `MAX_BOARDS` goes. `MAX_BUS_STOPS` becomes 5. A new `MAX_CARDS = 8` and
  `TRAM_CARDS = 2` join them, with one counting function, used by both config validation and Setup, that gives
  the Cards a set of rail directions and tram stops takes. `Settings.boards` and `Settings.bus_stops` lose
  their `max_length`.
- **Bus stop limit**: a field validator on `Settings.bus_stops` counts the stops that are not trams. It refuses
  more than 5 with a message such as "6 bus stops is more than the screen's 5: drop a bus stop". `get_settings`
  logs it at the location `bus_stops`.
- **Card limit**: a model "after" validator on `Settings` counts rail directions plus 2 per tram stop. It
  refuses more than 8 with a message such as "10 cards (rail directions plus 2 per tram stop) is more than the
  screen's 8: drop a direction, station or tram stop". It spans `boards` and `bus_stops`, so it is logged at the
  location `config`. It does not run when a field has already failed, as with any pydantic after-validator.
- **Setup run module** (`_pick_boards`): it tracks the Cards its boards use. It ends the station list, saying
  the screen fits no more, once 8 Cards are used. With 1 Card left, it asks for direction A only.
- **Setup directions module** (`ask_directions`): it gains a flag that skips direction B, saying the screen has
  room for one more direction only. That gives the same result as answering "No direction B" (#62).
- **Setup run module** (`_pick_stops`): it is given the Cards the boards already use. Before each list, it
  drops tram stops when fewer than 2 Cards are left and bus stops once 5 are picked, saying which kind no
  longer fits, once per kind. It ends when nothing is left to offer.
- No change to the feed, the dashboard schema or the screen template.

## Testing Decisions

- Test through the two existing entry seams, checking behaviour only: the `start_feed` fixture in the config
  tests (config text in, exit code and logged lines out), and `run_setup` with `ScriptedConsole` and a mocked
  upstream in the Setup tests (lists offered, lines said, `config.yml` written).
- Rework `test_feed_refuses_more_stations_or_stops_than_the_screen_holds` into the two new limits, with an
  at-the-limit config accepted for each. Rework the two Setup "fits no more" tests (4 stations, 6 stops) into
  the new limits.
- Prior art: the existing too-many tests named above. `test_setup.py` has `naptan_of`, `tfl_near_home`,
  `tfl_stop`, `station_lists`, `stop_lists`, `written_boards` and `written_stops`.
- Fixtures use made-up stop names and ids (the repo is public).

## Out of Scope

- The screen template, the CI screenshot's maximum and oversized fixtures, and the dashboard schema.
- Trimming an over-full config automatically: the feed refuses it, and the owner edits it.
- Any limit on the length of names, which the template already shortens with an ellipsis.

## Further Notes

- Breaking: a config that is valid today but overflows the screen (for example 6 bus stops, or 4 two-direction
  stations with a tram stop) is refused at start-up after this change. That is intended.
- feature/dashboard-screen's Capacity bullet says config validation does not yet refuse such configs. Update it
  to point here.
