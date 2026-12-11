# pi-trmnl

Deployment context for a self-hosted Terminus server that drives an e-ink display on a Raspberry Pi. It defines the project-specific names used across the README, compose file and scripts.

## Language

**Terminus**:
The open-source "bring your own server" app for TRMNL e-ink displays, run here as a Docker Compose stack on the Pi.
_Avoid_: TRMNL server, BYOS, the server

**pi-media**:
The NTFS USB disk on the Pi that holds all container data, config, logs and backups under `containers/terminus/`.
_Avoid_: media disk, USB drive, data disk
