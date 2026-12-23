# Home postcode in config.yml, and an interactive Setup

> The sleep window, the Quiet window and the `asleep` flag described here have since been removed: see the spec
> `feature/remove-sleep-window.md`.

## Problem Statement

Anyone who clones this repo has to build `config.yml` by hand. They run `find-stop` and `find-station` once per
name, guess which stop letter faces which way, and work out the CRS codes of each rail direction's destinations
from memory. The weather block wants latitude and longitude to 2 decimals, which nobody knows offhand. Nothing
helps them find what is actually near home, and the README describes this repo owner's Pi rather than a generic
install.

## Solution

`config.yml` names a **home postcode** instead of coordinates. The dashboard-feed turns it into coordinates
through postcodes.io when it first needs the forecast.

A new **Setup** command, `dashboard-feed setup`, run from a checkout, builds the rest of the file. The user copies
the keys-only template, fills in the TfL and rail keys, and runs Setup. Setup asks for the home postcode, lists
the rail stations within 1.5 km and the bus and tram stops within 1 km (nearest first, with their distance), lets
the user pick up to 4 stations and 6 stops, and builds each station's two directions from its live departure
board. It then writes a complete `config.yml` with the keys kept and default schedule, forecast length and
timezone. The README gains a generic, step-by-step install guide: keys, Setup, copying the file to the host's
config folder, Docker volumes, and starting the stack.

## User Stories

<!-- markdownlint-disable MD029 -->

### Home postcode at runtime

1. As the operator, I want `config.yml`'s `weather` block to take `postcode` and `days`, so that I give a postcode
   instead of looking up coordinates.
2. As the operator, I want a `weather` block that still gives `latitude` or `longitude` refused with a message
   saying to use `postcode`, so that an old config fails clearly instead of silently.
3. As the operator, I want a malformed postcode refused when the config loads, with the message naming the field
   but never its value, so that a typo is caught at startup without the postcode reaching the logs.
4. As the operator, I want the postcode stored in one normal form (upper case, one space before the last three
   characters), so that `sw1a1aa` and `SW1A 1AA` mean the same thing.
5. As a household member, I want the forecast shown once the feed has turned the postcode into coordinates, so
   that the weather strip works as before.
6. As a household member, I want trains and buses unaffected when postcodes.io is down or does not know the
   postcode, with weather shown as unavailable, so that one failing service never blanks the dashboard.
7. As the operator, I want the postcode lookup retried at most once every 10 minutes, never in the quiet window,
   and not repeated once it succeeds, so that it adds no calls beyond the weather's own budget.
8. As the operator, I want a failed lookup logged with its cause (HTTP status or error type, and "postcode not
   found" for a 404) but never the postcode, so that I can tell an outage from a wrong postcode without leaking
   the home location.
9. As the operator, I want Open-Meteo to receive coordinates rounded to 2 decimals, so that the forecast service
   is never told a more exact location than about 1 km.
10. As the operator, I want `config.yml` to refuse more than 4 rail stations or 6 bus and tram stops, so that a
    hand-edited config cannot overflow the screen or the call budget.

### Setup: keys and the file

11. As a new user, I want Setup to read the TfL and rail keys from the `config.yml` I prepared from the
    keys-only template, so that the keys are written once, by me, and never typed into a prompt.
12. As a new user, I want Setup to stop before asking anything when the file is missing, either key is missing,
    or either key is still the template's placeholder, saying which, so that I fix the file first.
13. As a new user, I want Setup to stop with a message naming the key when TfL or Rail Data Marketplace rejects
    it, so that I know which key to fix.
14. As a returning user, I want an existing `config.yml` copied to `config.yml.bak` before Setup replaces it, so
    that my earlier stations and comments are not lost.
15. As a user, I want nothing written when Setup is cancelled (Ctrl-C or end of input) or any service fails,
    with a message saying so and a non-zero exit, so that a half-finished run never leaves a broken config.
16. As a user, I want the written file checked against the same rules the feed applies before it is saved, so
    that a config Setup writes always starts the feed.
17. As a user, I want Setup to write the default schedule (sleep `"00:30"` to `"06:30"`, 60-second refresh),
    a 5-day forecast and `Europe/London` without asking, so that Setup stays focused on location.
18. As a user, I want Setup to run from a checkout and default to the repo root's `config.yml`, which git
    ignores, as does `config.yml.bak`, so that neither the keys nor the location can be committed.

### Setup: postcode

19. As a user, I want Setup to ask for my postcode and ask again, saying why, when it is malformed or
    postcodes.io does not know it, so that a typo costs one retry, not a restart.
20. As a user, I want the postcode Setup writes to be the normal form postcodes.io returns, so that the feed's
    lookup uses exactly what Setup checked.

### Setup: bus and tram stops

21. As a user, I want the bus and tram stops within 1 km in one arrow-key list after the rail stations, nearest
    first, each showing its name, stop letter, the direction it serves ("towards"), its routes and its distance
    in metres, so that I can recognise the stop I use.
22. As a user, I want to narrow the list by typing a route (such as a bus number) or part of a stop name, so
    that I find my stop among dozens.
23. As a user, I want to pick stops one at a time until I choose Done or reach 6, so that the screen and call
    budget are respected.
24. As a user, I want a tram stop picked once, the feed splitting it into its two directions as it does today,
    so that I do not have to know which platform is which.
25. As a user outside London, I want Setup to say that bus and tram boards need TfL, which covers London only,
    and write no bus stops, so that I still get a working rail-only config.
26. As a user whose TfL key is rejected or whose TfL call fails, I want Setup to say why (naming `tfl.app_key`
    when it is rejected) and still write my rail boards with no bus stops, so that the rail answers I gave are
    not lost.

### Setup: rail stations and directions

26. As a user, I want the active rail stations within 1.5 km listed nearest first, with their distance, so that
    I can pick up to 4.
27. As a user, I want Setup to show the final destinations on each picked station's live departure board, each
    with how many trains go there, and let me put each one in direction A, direction B or neither, so that I
    build directions from real services instead of memory.
28. As a user, I want each direction's label to default to "Towards `<its first destination>`" and to be editable,
    so that I can name it the way the household does.
29. As a user, I want to type station names for a direction when the board is empty (late at night) or a
    direction has no destinations yet, each name resolved to its CRS code, so that I can finish Setup at any
    hour.
30. As a user, I want a destination allowed in only one direction, so that the config Setup writes is valid.

### Documentation

31. As a new user, I want the README to walk through a generic install step by step: prerequisites, getting
    each key, preparing `config.yml` from the template, running Setup, copying the file to the host's config
    folder, the Docker volumes and `.env` values the stack needs, and starting and checking it, so that I can
    install without knowing this repo owner's Pi.
32. As a new user, I want `config.yml.template` to hold only the two keys, with comments pointing to Setup, so
    that the first step is obvious.

<!-- markdownlint-enable MD029 -->

## Implementation Decisions

- **ADR**: `.agent-docs/adr/0001-home-postcode-geocoded-at-runtime.md` records why the postcode is stored and
  geocoded at runtime rather than turned into coordinates by Setup.
- **Config schema (config module)**: `Weather` becomes `postcode` and `days` (1–7). `postcode` passes a UK
  postcode format check (outward code, a space optional, inward code of a digit and two letters, case
  insensitive) and is normalised to upper case with one space. The `extra="forbid"` rule already refuses
  `latitude` and `longitude`; a model validator turns their presence into a message that says to use `postcode`.
  Like the timezone validator, the postcode validator raises a message that never quotes the value.
  `Settings.boards` gets `max_length=4` and `Settings.bus_stops` `max_length=6`.
- **Postcode lookup (new postcode module)**: one async function takes an `httpx.AsyncClient` and a postcode and
  returns full-precision latitude and longitude from `GET https://api.postcodes.io/postcodes/<postcode>` (no
  key). A 404 raises an error whose cause is "postcode not found". Any other HTTP status or transport error raises
  with its status or error type. The postcode is never put into an exception message or log line. Setup calls the
  same function through `asyncio.run`.
- **Feed weather refresh (feed and weather modules)**: the feed holds the coordinates, unset at start. Inside the
  existing weather refresh, which already runs at most once every 10 minutes and never in the quiet window, the
  feed first looks up the postcode if the coordinates are unset. If that fails, it logs a warning with the cause,
  skips the forecast, and leaves weather as it is (unavailable until the first success). Once the lookup succeeds
  the coordinates are kept for the life of the process. `fetch_forecast` takes coordinates instead of reading
  them from `Weather`, and they are rounded to 2 decimals before being sent. The lookup counts against the same
  forecast deadline. `/dashboard.json` and its schema do not change.
- **Setup command (new setup package, wired in `__main__`)**: `main()` gains a `setup` subcommand with
  `--config-file`. Its default is `config.yml` at the git top level of the checkout (falling back to
  `../config.yml` relative to `dashboard-feed/`). `main()` gains a `console` keyword argument beside `transport`
  and `serve`, defaulting to one that uses `input()` and `print()`. The package splits into:
  - **keys**: reads only `tfl.app_key` and `rail.api_key` from the existing file with the config module's YAML
    loader. It refuses a missing file, a missing key, or a value still in the template's `<...>` placeholder
    form, naming which.
  - **console**: the seam. It asks a question and returns the answer, or prints a line. End of input raises
    the same cancellation as Ctrl-C.
  - **nearby**: bus and tram stops come from one TfL call,
    `GET /StopPoint?lat&lon&radius=1000&stopTypes=NaptanPublicBusCoachTram,NaptanMetroStation&modes=bus,tram`
    with `app_key`. It keeps stops whose modes include bus or tram and that have at least one line, sorted by the
    `distance` TfL returns. Rail stations stream the NaPTAN 910 file as find-station does. That parsing moves
    from the lookup module into a shared iterator yielding CRS, name, latitude, longitude and status, used by
    both find-station and Setup. It keeps active stations with a CRS within 1.5 km by haversine distance, one
    entry per CRS (the nearest), sorted nearest first. A progress line is printed before the 27 MB download.
  - **picker**: the console's arrow-key list, nearest first with Done last, picked one at a time until Done
    or the cap, which it announces. Typing filters the list (questionary's search filter, on for every
    pick-one list; the short destination tick lists stay unfiltered): it matches a route or the name, case
    insensitive. Revised for #44 after setup moved to arrow-key lists.
  - **directions**: one Rail Data Marketplace board call per picked station, using the rail module's board URL,
    header and 25-row limit. It groups services by final destination CRS with a count, and the user assigns each
    to A, B or neither. Labels default to "Towards `<name of the first destination assigned>`". The typed
    fallback resolves names with the shared NaPTAN iterator (one match is used, several are listed to pick from,
    none asks again). A CRS can only be assigned to one direction.
  - **writer**: builds the settings mapping in the config file's order (tfl, rail, schedule, boards, bus_stops,
    weather, timezone) with the defaults, validates it with `Settings.model_validate`, and dumps it with
    `yaml.safe_dump(sort_keys=False)` under a short header comment. Clock times are written quoted. It copies an
    existing file to `config.yml.bak`, then writes a temporary file in the same folder and renames it over
    `config.yml`.
- **Failures in Setup**: any `httpx.HTTPError` stops Setup with the service name (postcodes.io, TfL, NaPTAN,
  Rail Data Marketplace) and a one-line reason, as find-stop does today. 401 and 403 from TfL or Rail Data
  Marketplace say which key was rejected. The exception is TfL in the bus and tram step (#44): its failure is
  said, then the rail boards are written with no bus stops and Setup exits 0. A cancellation prints "Setup
  cancelled; nothing written". All of the others exit non-zero and write nothing.
- **Template and ignore rules**: `config.yml.template` keeps only `tfl.app_key` and `rail.api_key` placeholders,
  with comments saying to run Setup next. `.gitignore` gains `config.yml.bak`.
- **README**: a generic install section near the top, for a fresh clone on any Linux host with Docker. It covers
  prerequisites, getting each key, `.env`, the storage folders, building the dashboard-feed image on the host
  under the reader's own Docker Hub name, Setup, putting `config.yml` in `$DASHBOARD_FEED_ROOT/config/`, a table of
  the bind mounts and volumes with the `.env` value that sets each, and starting and checking the stack. The repo
  owner's pi-desktop Deploy and Storage layout sections stay, labelled as an example rather than the path. A test
  keeps the table in step with `docker-compose.yml`. The config reference describes `weather.postcode` and the caps.
  Revised for #46.
- **Unchanged**: `find-stop` and `find-station` keep their output; `/dashboard.json` keeps its contract.

## Testing Decisions

- Tests drive external behaviour at three seams, all but the console argument already in use:
  1. **Setup** through `main(["setup", "--config-file", <tmp>], transport=MockTransport, console=<scripted>)`.
     The scripted console replays answers and records output. Tests assert on the written `config.yml` (loaded
     through `Settings`), on `config.yml.bak`, on what is printed, and that nothing is written on cancellation or
     failure. No test reaches into the setup package's modules. Prior art: `test_find_stop.py`,
     `test_find_station.py` and `test_lookup_failures.py`, which run `main()` against MockTransport.
  2. **Runtime lookup** through the `Feed(settings, clock, transport)` harness and GET `/dashboard.json` in
     `test_weather.py`, with postcodes.io added to its `Upstream` router. Tests assert on `weather.status`, the
     postcodes.io and Open-Meteo requests made (including 2-decimal rounding and no repeat after success), and
     the logs (never the postcode).
  3. **Config rules** through the `start_feed` fixture in `conftest.py`. Tests assert on the exit code and the
     logged message for a malformed postcode, `latitude` or `longitude`, and too many stations or stops.
- Fixtures are synthetic and anonymised: invented postcodes in a valid format (such as `ZZ1 1ZZ`), invented stop
  names, NaPTAN ids and CRS codes, and coordinates not tied to any real home. The NaPTAN fixture gains
  coordinates and an inactive station. TfL radius and Rail Data Marketplace board fixtures are hand-built to the
  recorded shapes.
- Existing fixtures and tests that use `weather.latitude` and `longitude` (`conftest.VALID_CONFIG`,
  `test_weather.settings`) move to `postcode`.
- Coverage stays at or above 80%, enforced in CI.

## Out of Scope

- Editing an existing config in place; Setup always rebuilds it from the keys.
- Routed walking times, or any walking-time estimate.
- Bus and tram arrivals outside London (any non-TfL source).
- Prompting for the schedule, forecast days or timezone.
- Writing the `terminus` or `calendar` blocks.
- Copying the written file to a host, or running Setup inside the container.
- Changing `find-stop` or `find-station` output.

## Further Notes

- **Deploy order**: the deployed config on pi-media still has no `weather` block. Once the first slice ships, it
  needs `weather: {postcode, days}`, not latitude and longitude, before `dashboard-feed` is pulled, or the
  container will keep exiting and restarting. Running Setup from a checkout and copying the result over is the
  intended way to produce it.
- **Live checks (2026-12-16)**: TfL `StopPoint?lat&lon&radius` accepted 3000 m. It returned every stop in one
  unpaged response, with `distance`, `lines`, `stopLetter` and a `Towards` additional property. Tram stops come
  back as `NaptanMetroStation` with `940` ids. TfL rail stations carry `910G` ids and no CRS, which is why rail
  comes from NaPTAN. NaPTAN 910 rail StopPoints carry `Translation` latitude and longitude and a `Status`
  attribute. postcodes.io returns `result.latitude` and `result.longitude`, and answers an unknown postcode with
  `404 {"error": "Postcode not found"}`.
- The feed puts a train in a direction when any of its subsequent calling points (which include its final
  destination) is in that direction's list. So assigning final destinations is enough. A train to a destination
  never seen during Setup is not shown until the user adds it.
