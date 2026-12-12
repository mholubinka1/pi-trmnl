> Work complete — PR ready to merge.

# Issues: chore/deploy-compose-files-by-scp

## Deploy the Pi's compose files by scp

**GitHub issue**: #8

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 6

### What to build

`~/pi-trmnl` on the Pi holds only the deploy files and its own `.env`, and stays the directory the Terminus compose
project runs from. The README's Deploy and Update sections copy those files from an up-to-date `main` with scp,
replacing rsync, and the Files section and the table at the top say what is on the Pi. The compose header names
pi-desktop's reference copy at `docker/terminus/docker-compose.yml`, synced by hand and never run. Stories 11 and 12
of the tooling spec are marked superseded, and the old `chore/deploy-by-git` issues file is removed. A pi-desktop
issue asks for the reference copy.

### Acceptance criteria

- [x] Given the README, when I read Deploy, then it checks the deploy files match origin/main and copies exactly docker-compose.yml, .env.example and scripts/ to ~/pi-trmnl with scp -p, and `grep -n rsync README.md` finds nothing.
- [x] Given a changed deploy file, when I follow Update, then it points me to the same scp step and never touches the Pi's .env.
- [x] Given the README and the compose header, when I read them, then they name pi-desktop's reference copy at docker/terminus/docker-compose.yml, synced by hand and never run.
- [x] Given the PR, when CI runs, then lint and compose pass.
- [x] Given pi-desktop, when I list its issues, then one asks for the Terminus reference copy.

---
