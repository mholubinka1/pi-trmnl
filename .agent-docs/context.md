# pi-trmnl

Deployment context for a self-hosted Terminus server that drives an e-ink display on a Raspberry Pi. It defines the project-specific names used across the README, compose file and scripts.

## Language

**Terminus**:
The open-source "bring your own server" app for TRMNL e-ink displays, run here as a Docker Compose stack on the Pi.
_Avoid_: TRMNL server, BYOS, the server

**pi-media**:
The NTFS USB disk on the Pi that holds all container data, config, logs and backups under `containers/terminus/`.
_Avoid_: media disk, USB drive, data disk

**dashboard-feed**:
The Python service in this repo that collects trains, trams, buses, weather and calendar into one JSON document (`/dashboard.json`) for Terminus to render.
_Avoid_: the feed service, the API, the backend

**Quiet window**:
The time the dashboard-feed makes no upstream calls: from the Kindle's sleep start until 10 minutes before its sleep end, both set in `config.yml`'s `schedule` block.
_Avoid_: night mode, off hours

**Board**:
One block of departures on the screen: a rail station's direction, the tram stop, or a bus stop. Each board fails or goes stale independently.
_Avoid_: panel, widget, tile

**Deploy files**:
The only repo files the Pi holds: `docker-compose.yml`, `.env.example` and `scripts/`, copied by hand into `~/pi-trmnl`, the directory the Terminus containers' compose project runs from. The Pi has no git checkout.
_Avoid_: the checkout, the clone, the repo on the Pi

**Reference copy**:
pi-desktop's hand-synced copy of this repo's `docker-compose.yml`, kept for its inventory of the Pi's services and never run. This repo's file is the source of truth.
_Avoid_: mirror, deployed compose
