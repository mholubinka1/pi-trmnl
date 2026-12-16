> Work complete — PR ready to merge.

# Issues: chore/readme-config-scp

## Copy config.yml to pi-media without scp -p

**GitHub issue**: #37

**Blocked by**: None

**User stories**: 1

### What to build

The README's first-time deploy step 3 copies `config.yml` to the feed's config folder on pi-media with `scp -p`.
pi-media is NTFS, which refuses the preserved mode, so scp prints `remote fsetstat: Permission denied` even though
the copy works. Drop `-p` from that command. The deploy-files copy, which writes to the SD card, keeps `-p`.

### Acceptance criteria

- [x] Given the README's first-time deploy step 3, when I run its config.yml copy command from my Mac to pi-desktop, then it has no `-p`, prints nothing, and the Pi's config.yml matches the local file's size.

---
