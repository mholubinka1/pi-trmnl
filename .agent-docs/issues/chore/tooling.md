# Issues: chore/tooling

## Pre-commit hooks and CI gates around an empty dashboard-feed package

**GitHub issue**: not yet published

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 6, 7, 8, 9, 10

### What to build

An empty dashboard-feed uv project with one import test, the pinned pre-commit config from the plan (gitleaks
and a Conventional Commits commit-msg hook included), a `checks` workflow with `lint`, `test` and `compose` jobs
on ubuntu-24.04-arm (read-only permissions, SHA-pinned actions), and weekly Dependabot. After merge, protect
main (PR required, the three jobs required).

### Acceptance criteria

- [ ] Given a fresh clone, when I run `uv sync && uv run pre-commit install --install-hooks` and then `pre-commit run --all-files`, then every hook passes.
- [ ] Given a staged file containing a realistic API key, when I commit, then gitleaks blocks the commit.
- [ ] Given a commit message "update stuff", when I commit, then the commit-msg hook rejects it; and "chore: add tooling" is accepted.
- [ ] Given a PR, when CI runs, then lint, test and compose jobs run on ubuntu-24.04-arm with contents: read and every action pinned to a SHA.
- [ ] Given dashboard-feed coverage below 80%, when the test job runs, then it fails.
- [ ] Given an invalid docker-compose.yml, when the compose job runs `docker compose config` against .env.example, then it fails.
- [ ] Given the merged PR, when I open the repo's branch settings, then main requires a PR with lint, test and compose passing.

---

## Pi deploys from a git clone

**GitHub issue**: not yet published

**Blocked by**: None

**User stories**: 11, 12

### What to build

Replace the rsync'd `~/pi-trmnl` on the Pi with a git clone, keeping `.env`, and rewrite the README Deploy and
Update sections around `git pull` plus `docker compose pull`. Add a "Developing" section for the hook set-up.

### Acceptance criteria

- [ ] Given the Pi after migration, when I run `git -C ~/pi-trmnl status`, then it is a clean clone of main with .env present and untracked.
- [ ] Given the migration, when I run `docker compose ps`, then all four Terminus containers are healthy and the Kindle still gets a 200 from /api/display.
- [ ] Given the README, when I read Deploy and Update, then they use git clone/git pull and no longer mention rsync.

---
