#!/usr/bin/env bash
# Prepare Terminus storage on the pi-media USB disk (run on the Pi with sudo rights; safe to re-run):
#
#   $TERMINUS_ROOT/config/            .env (symlinked from the repo checkout by init-env.sh)
#   $TERMINUS_ROOT/data/postgres.img  ext4 image, loop-mounted at data/postgres via /etc/fstab
#   $TERMINUS_ROOT/data/{valkey,uploads}
#   $TERMINUS_ROOT/log/{postgres,valkey}
#   $TERMINUS_ROOT/backups/
#
# pi-media is NTFS (ntfs-3g), which cannot chmod/chown, and PostgreSQL refuses a data directory it
# does not own with mode 0700. So PostgreSQL gets its own small ext4 filesystem inside an image file.
# If that mount is missing, the database container fails to start (initdb cannot chmod on NTFS)
# instead of silently creating an empty database.
set -euo pipefail
cd "$(dirname "$0")/.."

root=$(sed -n 's/^TERMINUS_ROOT=//p' .env.example)
image_size=${IMAGE_SIZE:-4G}
media_mount=/mnt/media/pi-media

if ! mountpoint -q "$media_mount"; then
  echo "$media_mount is not mounted; refusing to create directories on the SD card." >&2
  exit 1
fi

mkdir -p "$root"/{config,backups} "$root"/data/{postgres,valkey,uploads} "$root"/log/{postgres,valkey}

img="$root/data/postgres.img"
mnt="$root/data/postgres"
if [[ ! -e $img ]]; then
  truncate -s "$image_size" "$img"     # sparse: uses only what PostgreSQL writes
  sudo /usr/sbin/mkfs.ext4 -q -F -L terminus-pg -m 0 "$img"
  echo "Created $img ($image_size, sparse)."
fi

fstab_line="$img $mnt ext4 loop,noatime,nofail,x-systemd.requires-mounts-for=$media_mount 0 0"
if ! grep -qF "$img" /etc/fstab; then
  sudo cp /etc/fstab "/etc/fstab.bak.$(date +%Y%m%d-%H%M%S)"
  echo "$fstab_line" | sudo tee -a /etc/fstab >/dev/null
  sudo systemctl daemon-reload
  echo "Added $img to /etc/fstab."
fi

if ! mountpoint -q "$mnt"; then
  sudo mount "$mnt"
fi
# The postgres image's entrypoint chowns its data directory to uid 70 on first start.
echo "Storage ready under $root:"
findmnt "$mnt"
