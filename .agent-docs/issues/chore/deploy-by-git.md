# Issues: chore/deploy-by-git

Split from `chore/tooling` so #7 could merge first. The spec is shared: `.agent-docs/specs/chore/tooling.md`.

## Pi deploys from a git clone

**GitHub issue**: #8

**Blocked by**: #7 (merge it first, so this PR runs under the hooks, CI and branch protection)

**User stories**: 11, 12 (in [the chore/tooling spec](../../specs/chore/tooling.md))

### What to build

Replace the rsync'd `~/pi-trmnl` on the Pi with a git clone, keeping `.env`, and rewrite the README Deploy and
Update sections around `git pull` plus `docker compose pull`.
(The "Developing" section for the hook set-up landed with #7.)

### Acceptance criteria

- [ ] Given the Pi after migration, when I run `git -C ~/pi-trmnl status`, then it is a clean clone of main with .env present and untracked.
- [ ] Given the migration, when I run `docker compose ps`, then all four Terminus containers are healthy and the Kindle still gets a 200 from /api/display.
- [ ] Given the README, when I read Deploy and Update, then they use git clone/git pull and no longer mention rsync.
