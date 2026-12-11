> Work complete — PR ready to merge.

# Issues: bugfix/terminus-uploads-ext4-loop-image

## Host: Terminus uploads on an ext4 loop image

**GitHub issue**: #4

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 6

### What to build

On pi-desktop, move Terminus's uploads off root-owned NTFS onto a 1 GB ext4 image, `data/uploads.img`, owned
by 1000:1000 and loop-mounted at `data/uploads` via `/etc/fstab` with the same options as `postgres.img`. Keep
the old directory as `data/uploads.ntfs-20261211`, copy its files in, and recreate only web and worker so
`/api/display` stops returning 500.

### Acceptance criteria

- [x] Given uploads.img is mounted at data/uploads, when I run findmnt on it, then it shows ext4 on a loop device.
- [x] Given web and worker were recreated, when the Kindle next polls, then the web log shows GET 200 for /api/display and the Kindle shows Terminus's 'no playlist' screen.
- [x] Given Terminus renders a new screen, when I list uploads, then the new PNG is owned by uid 1000 with mode 644.
- [x] Given the migration is done, when I list data/, then uploads.ntfs-20261211 still holds the original files.
- [x] Given the new fstab line, when I read it, then it matches postgres.img's options, including x-systemd.requires-mounts-for=/mnt/media/pi-media.
- [x] Given the fix is applied, when I check the postgres mount and the database/keyvalue containers, then they are unchanged and weren't restarted.

---

## setup-storage.sh and README cover uploads.img

**GitHub issue**: #5

**Blocked by**: #4

**User stories**: 7, 8

### What to build

Make `setup-storage.sh` create, register in fstab, mount, and chown (1000:1000) `uploads.img` through the same
helper used for `postgres.img`, and update the README storage section and compose header comment so they match the Pi.

### Acceptance criteria

- [x] Given the updated script, when I run bash -n and shellcheck, then both pass.
- [x] Given the already-fixed Pi, when I run the branch's setup-storage.sh there, then it changes nothing (no new fstab line, image or mount) and reports both mounts ready.
- [x] Given a fresh pi-media with no images, when the script runs, then it creates, registers and mounts uploads.img and chowns its root to 1000:1000 (checked by reading the code; not run on the live Pi).
- [x] Given the README, when I read the storage section, then it has a data/uploads.img row and no longer says uploads work on NTFS.

---
