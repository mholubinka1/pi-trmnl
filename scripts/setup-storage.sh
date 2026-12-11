#!/usr/bin/env bash
# Prepare Terminus storage on the pi-media USB disk (run on the Pi with sudo rights; safe to re-run):
#
#   $TERMINUS_ROOT/data/postgres.img  ext4 image, loop-mounted at data/postgres via /etc/fstab
#   $TERMINUS_ROOT/data/uploads.img   ext4 image, loop-mounted at data/uploads via /etc/fstab
#   $TERMINUS_ROOT/data/valkey
#   $TERMINUS_ROOT/log/{postgres,valkey}
#   $TERMINUS_ROOT/backups/
#
# pi-media is NTFS (ntfs-3g), which cannot chmod/chown: every file there is owned by root.
# - PostgreSQL refuses a data directory it does not own with mode 0700.
# - Terminus (uid 1000) chmods each upload it saves, which fails with EPERM on root-owned files.
# So both get their own small ext4 filesystem inside an image file. If the postgres mount is missing,
# the database container fails to start (initdb cannot chmod on NTFS) instead of silently creating
# an empty database.
set -euo pipefail
cd "$(dirname "$0")/.."

root=$(sed -n 's/^TERMINUS_ROOT=//p' .env.example)
media_mount=/mnt/media/pi-media

if ! mountpoint -q "$media_mount"; then
  echo "$media_mount is not mounted; refusing to create directories on the SD card." >&2
  exit 1
fi

mkdir -p "$root"/backups "$root"/data/{postgres,valkey,uploads} "$root"/log/{postgres,valkey}

# Create (once) a sparse ext4 image at $root/data/<name>.img, add it to /etc/fstab, and mount it
# at $root/data/<name>. Anything that already exists is left alone.
loop_image() {
  local name=$1 size=$2 label=$3
  local img="$root/data/$name.img" mnt="$root/data/$name"

  if [[ ! -e $img ]]; then
    # Build under a temporary name so an interrupted mkfs never leaves a half-made image behind.
    truncate -s "$size" "$img.tmp"     # sparse: uses only what is written
    sudo /usr/sbin/mkfs.ext4 -q -F -L "$label" -m 0 "$img.tmp"
    mv "$img.tmp" "$img"
    echo "Created $img ($size, sparse)."
  fi

  if ! grep -qF "$img" /etc/fstab; then
    sudo cp /etc/fstab "/etc/fstab.bak.$(date +%Y%m%d-%H%M%S)"
    echo "$img $mnt ext4 loop,noatime,nofail,x-systemd.requires-mounts-for=$media_mount 0 0" \
      | sudo tee -a /etc/fstab >/dev/null
    sudo systemctl daemon-reload
    echo "Added $img to /etc/fstab."
  fi

  if ! mountpoint -q "$mnt"; then
    if [[ -n $(ls -A "$mnt") ]]; then
      echo "$mnt is not mounted but holds files; mounting $img would hide them. Move them into the image first." >&2
      exit 1
    fi
    sudo mount "$mnt"
  fi
}

# The postgres image's entrypoint chowns its data directory to uid 70 on first start.
loop_image postgres "${IMAGE_SIZE:-4G}" terminus-pg

# Terminus runs as uid 1000 and must own its uploads directory.
loop_image uploads "${UPLOADS_IMAGE_SIZE:-1G}" terminus-uploads
sudo chown 1000:1000 "$root/data/uploads"

echo "Storage ready under $root:"
findmnt "$root/data/postgres"
findmnt "$root/data/uploads"
