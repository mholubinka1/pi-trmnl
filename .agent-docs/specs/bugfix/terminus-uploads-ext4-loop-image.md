# Move Terminus uploads onto an ext4 loop image

## Problem Statement

The Kindle gets no screen: every `GET /api/display` returns 500. Terminus saves each rendered PNG into
`/app/public/uploads`, then chmods it (Shrine's file-system storage). That directory is bind-mounted from
`data/uploads` on pi-media, which is NTFS mounted by ntfs-3g with `user_id=0,default_permissions`, so every
file is owned by root and the app (uid 1000) gets `Errno::EPERM` on the chmod. Rendering itself works. The
README wrongly says the uploads directory works fine on NTFS, and `setup-storage.sh` would recreate the broken
layout on a fresh install.

## Solution

Give uploads its own small ext4 filesystem inside `data/uploads.img` on pi-media, owned by 1000:1000 and
loop-mounted at `data/uploads` through `/etc/fstab`, the same pattern PostgreSQL already uses with
`data/postgres.img`. The compose file does not change: the bind mount source path is the same, only what is
mounted there changes. The old NTFS directory is kept as `data/uploads.ntfs-20261211` as a backup.
`setup-storage.sh` and the README are updated so a fresh install gets the same layout.

## User Stories

1. As the Kindle, I want `GET /api/display` to return 200, so that I can fetch and show my next screen.
2. As the operator, I want `data/uploads` to be an ext4 loop mount owned by 1000:1000, so that Terminus can
   chmod the files it writes.
3. As the operator, I want new upload PNGs owned by uid 1000 with mode 644, so that I can confirm the
   permission fix holds.
4. As the operator, I want the old NTFS uploads kept as `data/uploads.ntfs-20261211`, so that I can roll back.
5. As the operator, I want the uploads image mounted only after pi-media at boot, so that Terminus never writes
   uploads to the SD card.
6. As the operator, I want PostgreSQL, Valkey and the other services on pi-media left untouched, so that the
   fix carries no risk to them.
7. As someone setting up the Pi from scratch, I want `setup-storage.sh` to create, register and mount
   `uploads.img`, so that a fresh install does not hit the same EPERM.
8. As the operator, I want the README storage table and prose to describe `data/uploads.img`, so that the docs
   match the Pi.

## Implementation Decisions

- **Host (one-off, manual, on `pi-desktop`)**: create a 1 GB sparse `data/uploads.img` with
  `mkfs.ext4 -q -F -m 0 -L terminus-uploads`; move `data/uploads` to `data/uploads.ntfs-20261211` and create an
  empty mountpoint; append to `/etc/fstab` (diff shown to the user before saving):
  `<T>/uploads.img <T>/uploads ext4 loop,noatime,nofail,x-systemd.requires-mounts-for=/mnt/media/pi-media 0 0`,
  matching the live `postgres.img` line; `daemon-reload` and mount; copy the old files in and `chown -R 1000:1000`;
  recreate only `web` and `worker`.
- **setup-storage.sh**: factor the create-image / add-fstab-line / mount logic into one helper, called for
  postgres (`IMAGE_SIZE`, default 4G, label `terminus-pg`, same defaults as before) and uploads
  (`UPLOADS_IMAGE_SIZE`, default 1G, label `terminus-uploads`). After mounting, the uploads mount root is chowned
  to 1000:1000 (the uid the Terminus image runs as). It stays safe to re-run: an existing image, fstab line or
  mount is left alone. Both images also gain two safeguards from review: an image is built under a temporary
  name and moved into place, and the script refuses to touch the image or fstab while the unmounted mountpoint
  still holds files.
- **README**: add a `data/uploads.img` → `data/uploads/` row to the storage table; replace the sentence saying
  uploads work fine on NTFS with why they need their own ext4 image; update the setup-storage.sh description.
- **docker-compose.yml**: header comment only (data/uploads is also a loop-mounted image). No functional change.

## Testing Decisions

There is no automated test suite; this is infrastructure. The seam is the live host:

- `findmnt <T>/uploads` shows ext4 on a loop device.
- The Kindle's next request shows `GET 200 ... /api/display` in `docker compose logs -f web`.
- New PNGs in uploads are owned by 1000 with mode 644.
- The Kindle shows Terminus's "no playlist" screen (expected until a playlist is assigned).
- `setup-storage.sh`: `bash -n` and shellcheck locally, then a copy of the branch's script run on the fixed Pi
  must change nothing and only report the storage as ready (idempotence). The branch is not rsynced into
  `~/pi-trmnl`.

## Out of Scope

- Remounting the whole NTFS disk with different ownership (other services use it).
- An SD-card Docker volume for uploads (keeps writes off the SD card).
- PostgreSQL, Valkey and any non-Terminus service.
- Assigning a playlist to the Kindle.
- Reading or printing `.env`.

## Further Notes

Rollback: `sudo umount <T>/uploads`, remove the fstab line, `sudo rmdir <T>/uploads && sudo mv
<T>/uploads.ntfs-20261211 <T>/uploads`, then `docker compose up -d --force-recreate web worker`.
Pushing the branch or opening a PR needs the user's explicit go-ahead.
