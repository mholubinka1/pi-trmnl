# Tooling, CI and deploy-by-git for pi-trmnl

> **Superseded in part:** the git-clone deploy described below (Problem Statement, Solution, stories 11–12, and
> the Pi and README decisions) was replaced by `chore/deploy-compose-files-by-scp`. The Pi holds copied deploy
> files, not a git clone.

## Problem Statement

pi-trmnl is about to gain its first application code: the **dashboard-feed** service. Today the repo has no
pre-commit hooks, no CI and no branch protection. A real TfL key has already reached public `main` once,
through `config.yml.template`, because nothing checked for secrets. Deploys also copy the repo to the Pi with
rsync, so the Pi has no git history and can't simply pull a merged change.

## Solution

Add the quality gates first, around an empty dashboard-feed package: the pinned pre-commit config from the
engineering plan (gitleaks included), a commit-msg hook for Conventional Commits, one GitHub Actions checks
workflow, Dependabot and read-only workflow permissions. Once this merges, `main` is protected: a PR is required
and CI must pass. The Pi's `~/pi-trmnl` becomes a git clone, so deploying is `git pull` followed by
`docker compose pull`.

## User Stories

1. As the developer, I want one command (`uv sync && uv run pre-commit install --install-hooks`) to set up a new
   machine, so that local checks match CI.
2. As the developer, I want every hook in the plan's table to run on commit, so that formatting, lint, types,
   security and spelling problems never reach a PR.
3. As the developer, I want gitleaks to block a commit containing an API key, so that the `config.yml.template`
   leak cannot recur.
4. As the developer, I want a commit-msg hook that rejects non-Conventional-Commit messages, so that history
   stays consistent.
5. As a reviewer, I want CI to run `pre-commit run --all-files` and `uv run pytest` with coverage on every PR and
   push to main, so that a PR that passes locally also passes in CI.
6. As a reviewer, I want CI to fail when dashboard-feed coverage is under 80%, so that the agent standard is
   enforced by the pipeline.
7. As a reviewer, I want CI to run `docker compose config` against `.env.example`, so that a broken
   docker-compose.yml fails the PR.
8. As the repo owner, I want workflows read-only by default with actions pinned to commit SHAs, so that a
   compromised action cannot write to the repo.
9. As the repo owner, I want Dependabot to raise weekly PRs for Actions, Python dependencies and the Docker
   base image, so that pins stay current.
10. As the repo owner, I want `main` to require a PR and green CI once this merges, so that nothing unchecked
    lands.
11. *(Superseded by `chore/deploy-compose-files-by-scp`: the Pi holds copied deploy files, not a git clone.)*
    As the operator, I want `~/pi-trmnl` on the Pi to be a git clone, with `.env` and the rest of the deployment
    kept, so that a deploy is `git pull`.
12. *(Superseded by `chore/deploy-compose-files-by-scp`.)*
    As the operator, I want the README Deploy and Update sections to describe the git-based flow and the
    developer set-up, so that the docs match the Pi.

## Implementation Decisions

- **dashboard-feed package**: a new `dashboard-feed/` project directory with `pyproject.toml` (Python 3.13,
  uv-managed, `uv.lock` committed) and a `src/dashboard_feed` package holding only a version string and an
  importable entry point. One test proves the package imports. Tool config (pytest, coverage `fail_under = 80`,
  bandit, mypy strict, isort `profile = "black"`, pylint) lives in this `pyproject.toml`.
- **Pre-commit config**: a repo-root `.pre-commit-config.yaml` with the hooks and versions from the plan's table,
  including check-yaml, hadolint-py (it passes with no Dockerfile yet), the local pylint and pytest hooks run
  through `uv run` inside `dashboard-feed`, and conventional-pre-commit at the `commit-msg` stage. Also
  `.markdown-link-check.json`, `.yamllint` and a codespell exclusion for `uv.lock`. The real
  `engineering-plan.md` stays git-ignored.
- **CI**: one `checks` workflow on `pull_request` and on `push` to main, on `ubuntu-24.04-arm`, with
  `permissions: contents: read` and every action pinned by SHA. Jobs in this PR: `lint`, `test`, `compose`.
  The `image`, `publish` and `template` jobs arrive in later specs.
- **Dependabot**: `.github/dependabot.yml`, weekly, for `github-actions`, `uv` (dashboard-feed) and `docker`
  (dashboard-feed; it starts working once the Dockerfile exists).
- **Branch protection**: set by hand in the GitHub settings after merge (PR required, `lint`, `test` and
  `compose` required). It isn't scripted, so the README records it.
- **Pi**: one-off manual migration. Move the current `~/pi-trmnl` aside, `git clone` it fresh, then move back
  the untracked `.env`. The stack keeps running, because compose project name `terminus` and `TERMINUS_ROOT`
  don't change.
- **README**: the Deploy section changes from rsync to `git clone` / `git pull`, and a new "Developing" section
  covers setting up the hooks.

## Testing Decisions

- The seam is CI itself. A PR with all hooks passing goes green. A throwaway commit with a fake
  `api_key = "<32 hex chars>"` fails gitleaks locally, and a message like `update stuff` fails the commit-msg
  hook. These are shown in the PR description, not committed.
- The single pytest test checks that `dashboard_feed` imports and exposes its version. Its only purpose is to
  prove the pipeline wiring.
- Prior art: the user's hypervolt-octopus-scheduler, hueshift2 and bromley-bin-reminder repos use the same
  uv + pre-commit + Actions layout.

## Out of Scope

- Any feed behaviour, Dockerfile or image publishing (see feature/transport-feed).
- Rewriting git history for the leaked key. That is done separately, before this branch, and the key is
  regenerated in the TfL portal.

## Further Notes

- Blocked by: nothing. The first PR in the dashboard sequence.
- The pytest hook runs on every commit (`always_run`), so the suite must stay under about 5 seconds.
