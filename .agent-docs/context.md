# pi-trmnl

Deployment context for a self-hosted Terminus server that drives an e-ink display on a Raspberry Pi. It defines the project-specific names used across the README, compose file and scripts.

## Language

### Services and storage

**Terminus**:
The open-source "bring your own server" app for TRMNL e-ink displays, run here as a Docker Compose stack on the Pi.
_Avoid_: TRMNL server, BYOS, the server

**dashboard-feed**:
The Python service in this repo that collects trains, trams, buses, weather and calendar into one JSON document (`/dashboard.json`) for Terminus to render.
_Avoid_: the feed service, the API, the backend

**pi-media**:
The NTFS USB disk on the Pi that holds all container data, config, logs and backups under `containers/terminus/`.
_Avoid_: media disk, USB drive, data disk

### Display

**Board**:
One block of departures on the screen: a rail station's direction, the tram stop, or a bus stop. Each board fails or goes stale independently.
_Avoid_: panel, widget, tile

**Card**:
One rail direction's or one tram stop's place in the screen's grid; a tram stop's card lists both directions' next arrivals together. The screen holds at most 8 cards and, below them, 5 bus stops.
_Avoid_: slot, tile

**Quiet window**:
The time the dashboard-feed makes no upstream calls: from the Kindle's sleep start until 10 minutes before its sleep end, both set in `config.yml`'s `schedule` block.
_Avoid_: night mode, off hours

**Refresh**:
One round of upstream calls, one per rail station and one per bus or tram stop (plus a StopPoint lookup for a stop with no Stop identity yet), made at most once a minute however often Terminus asks, with requests in between answered from the last refresh. Line status is refreshed at most every 15 minutes. A board's `fetched_at` records its last successful refresh.
_Avoid_: poll, sync, update

**Stop identity**:
A bus stop's name, letter and towards, or a tram stop's name: from its last arrivals that had any or, before those, from a one-off TfL StopPoint lookup. It stays shown while nothing is due or the stop's call fails.
_Avoid_: stop info, stop metadata

**Part of the day**:
One of the four windows the Today section shows the weather by: Morning 06–12, Afternoon 12–18, Evening 18–24 and Overnight 00–06, the night that ends today's day. Today shows the current part and up to the next two, never tomorrow's Morning.
_Avoid_: window, block, period

**Line status**:
A card's current disruption, shown in its title only when the service is not running normally: TfL's status for a tram stop's or a TfL rail line's stop, or a National Rail incident at the station.
_Avoid_: service status, health

**Next disruption**:
The earliest known disruption, current or planned, that affects a card's station or stop, or failing that the earliest further along its trains' way. An unplanned National Rail incident comes before planned work at the station. It is shown in the Disruptions section with its days and summary.
_Avoid_: planned works, alert

**Bin day**:
The next council waste collection and the bins it takes, published by the bin reminder on pi-media and shown in the header.
_Avoid_: bin collection, waste day

### Configuration

**Setup**:
The interactive `dashboard-feed setup` command, run in a terminal from a checkout or in the image, that turns a postcode and the user's picks into a complete `config.yml`. It needs the TfL and rail keys already in that file.
_Avoid_: wizard, installer, onboarding

**Search radius**:
The straight-line distance from the home postcode within which Setup offers stations and stops: 1.5 km for rail stations, 1 km for bus and tram stops.
_Avoid_: walking radius, 30-minute walk, catchment

**Home postcode**:
The UK postcode in `config.yml`'s `weather` block. The feed turns it into coordinates for the forecast and air quality, and Setup uses it to find nearby stations and stops.
_Avoid_: location, address

**Rain stops**:
The time in the header when it is wet now (drizzle, rain or thunder) and a later hour today is forecast dry: the first such hour. Shown only when both hold.
_Avoid_: rain ends, dry spell

### Deployment

**Deploy files**:
The only repo files the Pi holds, in `~/pi-trmnl`: `docker-compose.yml`, `.env.example` and `scripts/`. The Pi has no git checkout.
_Avoid_: the checkout, the clone, the repo on the Pi

**Reference copy**:
pi-desktop's hand-synced copy of this repo's `docker-compose.yml`, kept for its inventory of the Pi's services and never run. This repo's file is the source of truth.
_Avoid_: mirror, deployed compose
