# Deploy the Pi's compose files by scp instead of rsync

## Problem Statement

The README tells the operator to rsync this repo from the Mac into `~/pi-trmnl` on the Pi. rsync copies the Mac's
whole working tree: uncommitted edits, an unmerged branch, and any file not excluded by name. Yet the Pi needs only
three things, and only rarely: first set-up, a Terminus upgrade, a compose change, or recovery. `docker compose up -d`
is a one-off run there, not a deploy loop. Nothing in either repo records that pi-desktop, which keeps a compose file
for every service on the Pi, should hold a copy of this stack too.

## Solution

`~/pi-trmnl` holds only the **deploy files** (`docker-compose.yml`, `.env.example` and `scripts/`) plus the Pi's own
`.env`. It stays the directory the Terminus compose project runs from. When a deploy file changes, the operator
updates `main` on the Mac and copies exactly those files with `scp`. There is no rsync and no git on the Pi. This
repo's `docker-compose.yml` stays the source of truth. pi-desktop gets a **reference copy** at
`docker/terminus/docker-compose.yml`, synced by hand and never run, through a separate pi-desktop issue.

This supersedes stories 11 and 12 of `chore/tooling`, which planned a git clone on the Pi.

## User Stories

1. As the operator, I want the README Deploy section to copy only the deploy files from an up-to-date `main` with
   `scp`, so that nothing unmerged or unrelated reaches the Pi.
2. As the operator, I want the README Update section to say how to copy a changed deploy file over, so that compose
   and script changes reach the Pi the same way.
3. As the operator, I want the Pi's `.env` never to be copied or overwritten by a deploy, so that its secrets and
   passwords survive every deploy.
4. As the operator, I want the README to contain no rsync command and no git step on the Pi, so that the docs match
   how the Pi is actually run.
5. As the maintainer, I want the compose header and the README to name pi-desktop's reference copy and say it is
   synced by hand, so that a compose change is copied there too and nobody runs it.
6. As the maintainer, I want a pi-desktop issue for adding the reference copy, so that pi-desktop's inventory gets
   updated in its own PR.

## Implementation Decisions

- **README, Deploy**: replace the rsync line with these steps:
  - check that the deploy files match `origin/main` (`git fetch`, then `git diff origin/main` and
    `git status --ignored` must print nothing), with the checks chained to the copy so a failure stops it;
  - on first set-up only, create the folder: `ssh pi@pi-desktop mkdir -p ~/pi-trmnl`;
  - copy the files: `scp -p docker-compose.yml .env.example pi@pi-desktop:~/pi-trmnl/`, then
    `scp -rp scripts pi@pi-desktop:~/pi-trmnl/`. The `-p` keeps the scripts executable.

  The first-time steps on the Pi are unchanged: setup-storage, init-env, then `up -d`.
- **README, Update**: the line "rsync it over first" becomes "copy the changed deploy files over with scp (see
  Deploy)". The `TERMINUS_VERSION` flow is unchanged, and Terminus stays off watchtower.
- **README, Files and the table at the top**: state that `~/pi-trmnl` holds only the deploy files and `.env`, not a
  checkout, and name pi-desktop's reference copy.
- **Compose header**: one comment line naming the reference copy at pi-desktop's
  `docker/terminus/docker-compose.yml`, to be kept in sync by hand. It stays a comment, so the compose file is
  otherwise unchanged.
- **Glossary**: "Deploy files" and "Reference copy" were added to `context.md` during design.
- **Tooling spec**: mark stories 11 and 12 as superseded by this spec.
- **GitHub**: rewrite issue #8 to this scope, and open a pi-desktop issue for the reference copy.

## Testing Decisions

- The seam is the existing CI:
  - `compose` runs `docker compose config` on the compose file;
  - `lint` runs markdownlint and the link check on the README and the docs.
- Acceptance check, run by hand and shown in the PR:
  - `grep -n rsync README.md` finds nothing;
  - the scp commands name exactly `docker-compose.yml`, `.env.example` and `scripts/`.
- No new automated tests. There is no code to test.

## Out of Scope

- Any change to the running Pi. Its containers, `.env` and `~/pi-trmnl` stay as they are.
- Watchtower and the dashboard-feed service (#13).
- Automated deploys, and a git checkout on the Pi.
- Editing pi-desktop itself. That has its own issue and PR.

## Further Notes

- `docker compose up -d` runs only for first set-up, upgrades, compose changes and recovery.
- `scripts/backup.sh` runs `docker compose exec` from `~/pi-trmnl`, so the compose file must stay there.
