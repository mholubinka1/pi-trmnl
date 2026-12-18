> Work complete — PR ready to merge.

# Issues: feature/postcode-setup

## Home postcode drives the forecast

**GitHub issue**: #41

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 6, 7, 8, 9, 10

### What to build

`config.yml`'s `weather` block takes `postcode` and `days` instead of latitude and longitude, and refuses more
than 4 rail stations or 6 bus and tram stops. The feed looks the postcode up on postcodes.io inside the existing
weather refresh, keeps the coordinates once found, and sends Open-Meteo 2-decimal coordinates. A failed lookup
leaves weather unavailable and transport intact, and never logs the postcode. The template and README config
reference describe the new block, and the deploy note warns that pi-media's config needs it before the next pull.

### Acceptance criteria

- [x] Given a config whose weather block has a postcode and days, when postcodes.io and Open-Meteo answer and Terminus GETs /dashboard.json, then weather is available with the forecast and validates against the schema.
- [x] Given postcodes.io returns coordinates with more than 2 decimals, when the feed fetches the forecast, then Open-Meteo is asked for those coordinates rounded to 2 decimals.
- [x] Given a successful postcode lookup, when the weather refreshes again 10 minutes later, then postcodes.io is not called again.
- [x] Given postcodes.io fails with 503, when Terminus GETs /dashboard.json, then weather is unavailable, the rail and bus boards are intact, and the log names the status but not the postcode.
- [x] Given postcodes.io answers 404, when the weather refreshes, then weather is unavailable and the log says the postcode was not found without quoting it.
- [x] Given a failed lookup, when the next weather refresh is due 10 minutes later and postcodes.io answers, then weather becomes available.
- [x] Given repeated GETs within 10 minutes while postcodes.io keeps failing, when they complete, then postcodes.io was called once.
- [x] Given the quiet window, when Terminus GETs /dashboard.json, then neither postcodes.io nor Open-Meteo is called.
- [x] Given a postcode written in lower case without a space, when the feed starts, then it loads and looks up the postcode in upper case with one space.
- [x] Given a malformed postcode, when the feed starts, then it exits naming weather.postcode and the log does not contain the value.
- [x] Given a weather block with latitude and longitude, when the feed starts, then it exits with a message saying to use postcode.
- [x] Given 5 rail stations or 7 bus and tram stops, when the feed starts, then it exits naming boards or bus_stops.

---

## Setup writes a config from the keys and a postcode

**GitHub issue**: #43

**Blocked by**: #41

**User stories**: 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 32

### What to build

The first end-to-end Setup: `dashboard-feed setup` reads the two keys from the repo root's `config.yml`, asks for
the home postcode until postcodes.io accepts it, and writes a complete, valid config with no stations or stops, the
keys kept, and the default schedule, 5 forecast days and Europe/London. It backs up an existing file, writes
atomically, writes nothing on cancellation or failure, and runs behind the new console seam on `main()`. The
template becomes keys-only and `config.yml.bak` is gitignored.

### Acceptance criteria

- [x] Given a config.yml holding only real-looking TfL and rail keys, when the user runs setup and enters a known postcode, then config.yml is a valid config with the keys unchanged, weather.postcode set to postcodes.io's form of the postcode, 5 days, the default schedule, Europe/London and no stations or stops.
- [x] Given no config.yml, when the user runs setup, then it exits non-zero saying to copy the template and fill in the keys, and asks nothing.
- [x] Given a config.yml whose rail key is still the template placeholder, when the user runs setup, then it exits non-zero naming rail.api_key, and asks nothing.
- [x] Given a malformed postcode entered first, when the user then enters a known postcode, then setup says the first was not a valid postcode and continues with the second.
- [x] Given postcodes.io answers 404 for the entered postcode, when the user then enters a known postcode, then setup says the first was not found and continues with the second.
- [x] Given postcodes.io fails with 503, when the user enters a postcode, then setup exits non-zero naming postcodes.io and the reason, and config.yml is unchanged.
- [x] Given a complete existing config.yml, when setup finishes, then config.yml.bak holds the previous file byte for byte and config.yml holds the new config.
- [x] Given setup is part way through, when input ends or the user presses Ctrl-C, then it prints "Setup cancelled; nothing written", exits non-zero, and leaves config.yml unchanged with no config.yml.bak.
- [x] Given setup is run with no --config-file, when it starts, then it uses config.yml at the checkout's root.
- [x] Given the written config.yml, when the feed starts on it, then it loads without error.

---

## Setup picks nearby bus and tram stops

**GitHub issue**: #44

**Blocked by**: #43

**User stories**: 21, 22, 23, 24, 25, 26

### What to build

After the rail stations, Setup lists the bus and tram stops within 1 km from one TfL radius call in an arrow-key
list, nearest first, with name, stop letter, towards, routes and distance, and Done last. Typing filters the
list. The user picks one at a time up to 6, written to `bus_stops` in pick order. Outside London it explains
TfL's coverage and writes no stops. A TfL failure is said, and the rail boards are still written with no stops.

### Acceptance criteria

- [x] Given TfL returns stops within 1 km, when setup reaches bus and tram after rail, then one arrow-key list shows them nearest first, each with name, stop letter, towards, routes and metres, and Done last.
- [x] Given the list, when the user types a route number or part of a name, then only matching stops are shown, case insensitive.
- [x] Given the user picks two stops and then Done, when setup finishes, then bus_stops holds their NaPTAN ids in pick order, and a picked stop leaves the list.
- [x] Given 6 stops are picked, when setup would ask for another, then it says the screen fits no more than 6 stops and moves on.
- [x] Given a tram stop is picked, when setup finishes, then bus_stops holds its one 940 id.
- [x] Given TfL returns stops with no lines, or modes other than bus and tram, when setup lists them, then they are not listed.
- [x] Given TfL returns no stops, when setup reaches bus and tram, then it says bus and tram boards need TfL, which covers London only, and writes bus_stops as an empty list.
- [x] Given TfL rejects the app key with 401 or 403, when setup searches, then it names tfl.app_key, writes the rail boards with bus_stops as an empty list and exits 0.
- [x] Given any other TfL failure (timeout, 5xx or an unreadable body), when setup searches, then it says TfL failed and why, writes the rail boards with no stops and exits 0.
- [x] Given setup searches TfL, when the request is made, then it asks for a 1000 m radius around the postcode's full-precision coordinates and carries the app key.
- [x] Given stops were picked, when setup finishes, then the closing line no longer says to add bus or tram stops by hand.

---

## NaPTAN stations carry their location and status

**GitHub issue**: #42

**Blocked by**: None

**User stories**: 26, 29 (prefactor)

### What to build

Move the NaPTAN 910 download and parsing out of find-station into one shared reader that yields each rail
station's CRS, name, latitude, longitude and status, so that Setup can search by distance and resolve typed names
with the same code. find-station keeps its exact output.

### Acceptance criteria

- [x] Given the NaPTAN fixture, when find-station is run with a name, then its output is unchanged from today.
- [x] Given the NaPTAN fixture gains coordinates and an inactive station, when find-station is run with a name matching the inactive station, then it is still listed as today.

---

## Setup picks nearby rail stations and builds their directions

**GitHub issue**: #45

**Blocked by**: #43, #42

**User stories**: 13, 26, 27, 28, 29, 30

### What to build

Setup lists the active rail stations within 1.5 km from NaPTAN, nearest first, and the user picks up to 4. For
each, Setup reads the live board, shows its final destinations with train counts, and the user puts each in
direction A, B or neither, then accepts or edits the "Towards …" labels. An empty board, or a direction left
empty, falls back to typed station names resolved to CRS codes. The stations are written to `boards` in pick
order.

### Acceptance criteria

- [x] Given NaPTAN has three active stations within 1.5 km, one inactive station within 1.5 km and one active station further away, when setup lists stations, then only the three are shown, nearest first, each with its distance in metres.
- [x] Given a station with two NaPTAN entries for one CRS, when setup lists stations, then it appears once.
- [x] Given setup is about to download NaPTAN, when it starts, then it prints a progress line first.
- [x] Given a picked station whose board has trains to three destinations, when setup shows them, then each destination appears once with its count of trains.
- [x] Given the user puts two destinations in A and one in B and accepts the default labels, when setup finishes, then the board has directions "Towards `<first A destination>`" and "Towards `<B destination>`" with those CRS codes.
- [x] Given the user types a new label for direction A, when setup finishes, then that label is written.
- [x] Given a destination is already in A, when the user tries to put it in B too, then setup refuses and asks again.
- [x] Given the board is empty, when setup builds directions, then it asks for station names for each direction and writes the CRS codes they resolve to.
- [x] Given a typed name matches several stations, when setup resolves it, then it lists them to pick from; and when it matches none, it says so and asks again.
- [x] Given the user has picked 4 stations, when setup would ask for another, then it says the screen fits no more and moves on.
- [x] Given Rail Data Marketplace rejects the key with 401 or 403, when setup reads a board, then it exits non-zero naming rail.api_key and config.yml is unchanged.
- [x] Given no active station within 1.5 km, when setup reaches rail, then it says none was found and writes boards as an empty list.

---

## README walks through a generic install

**GitHub issue**: #46

**Blocked by**: #44, #45

**User stories**: 31

### What to build

A step-by-step install section for anyone cloning the repo: prerequisites, getting the TfL and Rail Data
Marketplace keys, preparing `config.yml` from the template, running Setup, copying the file to the host's config
folder, the Docker volumes and `.env` values the stack needs, then starting and checking it. The repo owner's
pi-media layout becomes an example rather than the only path.

### Acceptance criteria

- [x] Given a reader with a fresh clone and no knowledge of pi-media, when they follow the install section top to bottom, then every command and path they need is given in order, with host-specific values marked as theirs to choose.
- [x] Given the install section, when it describes the stack's storage, then it names each Docker volume or bind mount, what it holds, and which .env value sets it.
- [x] Given the README, when it describes config.yml, then it points to Setup for building the file and documents weather.postcode and the 4-station and 6-stop limits.

---
