# CI jobs grouped by kind of failure, logged in to Docker Hub

## Problem Statement

The required `image` check on PR #50 failed three times, for a reason unrelated to the PR. Its anonymous pull of
the Python base image from Docker Hub was refused by Docker's auth endpoint with "429 too many failed login attempts
for username or IP address". The cause was the shared GitHub runner IP, which this repo doesn't control. PR #50
could not merge.

The CI also has six small jobs with lowercase ids and unnamed steps, which matches none of the owner's other repos.
Every PR-title edit re-runs the whole workflow. The owner wants one CI convention that every repo follows. It
should group related checks, but a flaky step must never force the long jobs to run again.

## Solution

CI is restructured to the convention in ADR 0002, and every Docker Hub pull logs in first.

- One workflow, `CI`, has three jobs that run on pull requests:
  - **Lint, Scan and Validate** is a fast gate.
  - **Run Tests** and **Build Image** run in parallel once the gate passes.
  - **Publish Image** runs on `main` only, after both.
- Build Image logs in to Docker Hub before it pulls anything, and retries the pulls when the registry glitches.
- The PR-title check moves to its own small workflow, `PR Title`, so editing a title re-checks only the title.
- Branch protection on `main` switches to the new check names at merge.
- PR #50 then passes once `main` is merged into it.

## User Stories

1. As the owner, I want every Docker Hub pull in CI made after logging in to my account, so that other tenants of
   a shared runner IP can't block my builds.
2. As the owner, I want a pull request from a fork, which gets no secrets, to still build its image by pulling
   anonymously, so that outside contributions aren't blocked outright.
3. As the owner, I want a registry glitch during Build Image to be retried within the job, so that one flaky pull
   doesn't fail the check.
4. As the owner, I want a registry failure to re-run only Build Image, never the tests, so that I don't wait for
   long jobs again.
5. As the owner, I want a lint failure to stop the run before the long jobs start, so that bad pushes don't spend
   runner minutes.
6. As the owner, I want the jobs named "Lint, Scan and Validate", "Run Tests", "Build Image" and "Publish Image",
   in a workflow called "CI" in `ci.yml`, so that every repo's checks read the same.
7. As the owner, I want every step named, so that a run's log reads as a list of what happened.
8. As the owner, I want editing a PR title to re-run only a small "Check PR Title" job, so that fixing a title is
   quick and doesn't re-run CI.
9. As the owner, I want `main`'s required checks switched to the new names at the moment this PR merges, so that
   `main` is never left without required checks and this PR isn't blocked by checks that no longer exist.
10. As the owner, I want to be able to run CI by hand on `main` and have it publish, so that I can republish the
    image without a code change.
11. As the owner, I want the paradigm recorded as an ADR, so that the other repos can be moved to it later and
    nobody "fixes" it back.
12. As a reader of the README, I want the CI section to describe the new jobs, workflows and required checks, so
    that it matches what runs.
13. As the owner, I want PR #50's checks to pass after `main` is merged into it, so that the NaPTAN slice can merge.

## Implementation Decisions

- **The checks workflow becomes `ci.yml`, named `CI`.**
  - **Triggers:** `pull_request` (opened, synchronize, reopened, with no `edited`), `push` to `main`, and
    `workflow_dispatch`. The existing `contents: read` permission and the concurrency group stay as they are.
  - **`lint-scan-validate`**, "Lint, Scan and Validate": checkout with full history, set up uv, `uv sync --locked`,
    pre-commit on all files except the pytest hook (Run Tests runs the suite), the manual-stage gitleaks history scan, and `docker compose config` against
    `.env.example`. This last step was the `compose` job.
  - **`run-tests`**, "Run Tests", needs the gate: checkout, set up uv, `uv sync --locked`, pytest. The 80%
    coverage gate stays in pytest's config.
  - **`build-image`**, "Build Image", needs the gate:
    - Inside `nick-fields/retry`, pinned by commit SHA like every other action here, with 3 attempts 15 s apart: log
      in to `docker.io` with `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN`, then pull the base images named in the
      Dockerfile's `FROM` lines and the digest-pinned trivy image. Only the login and the pulls are retried.
    - When either secret is empty, as on a fork's PR, the step prints a notice and pulls anonymously.
    - Build the image once, run the smoke test (which already uses `--pull never`), save the image, and run the
      scan once. A build or vulnerability failure is never retried.
    - Upload the image artifact on `main`, for a push or a manual run.
    - `docker logout docker.io` runs under `always()`.
  - **`publish-image`**, "Publish Image", needs `run-tests` and `build-image`. It runs on `main` for a push or a
    manual run: download the artifact, tag it, log in, push `:<sha>` and `:latest`, and log out. This is
    unchanged apart from the names and the added manual trigger.
  - Every step has a `name:`.
- **New workflow `pr-title.yml`, named `PR Title`.** It runs on `pull_request` (opened, edited, synchronize,
  reopened) and has one job, `check-pr-title` ("Check PR Title"). The job runs the existing conventional-pre-commit
  hook against the title, passed through a file as today, so nothing in the title is executed.
- **Secrets:** `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` are now read by Build Image as well as Publish Image. They
  stay plain repo secrets, and the token keeps its read and write scope.
- **Branch protection:** the required checks change from `lint`, `test`, `compose`, `image`, `pr-title` to
  "Lint, Scan and Validate", "Run Tests", "Build Image" and "Check PR Title". The switch is one `gh api` call made
  after asking the owner, once this PR's new checks are green and just before merging.
- **README:** the Developing section's CI paragraph is rewritten for the two workflows, the job names, the login
  and fallback, and the new required checks.
- **ADR 0002** records the paradigm for every repo.
- **Dependabot:** the existing github-actions ecosystem already covers the new action pin.

## Testing Decisions

- Workflows are tested through their real behaviour, not their YAML structure.
- **This PR's own run is the highest seam:**
  - The three CI jobs pass under their new names, with Run Tests and Build Image starting only after the gate.
  - The Build Image log shows a successful login before the first pull.
  - Check PR Title passes on the PR's conventional title.
- **Locally:** the existing pre-commit hooks actionlint and yamllint lint both workflow files.
- **After merge:**
  - `main`'s run shows Publish Image pushing `:<sha>` and `:latest`.
  - Merging `main` into `feature/postcode-setup` makes PR #50's new checks run and pass.
- **Prior art:** `chore/ci-pr-titles-codeowners`, whose highest seam was also its PR's own run.

## Out of Scope

- Moving home-monitoring, hypervolt-octopus-scheduler, hueshift2 and bromley-bin-reminder to the convention. Each
  is a later PR of its own, pointing at ADR 0002.
- Mirroring images away from Docker Hub.
- Path-based change classification to skip jobs, as home-monitoring does.
- Changing what the hooks, tests, smoke test or trivy scan check.

## Further Notes

- The failing error came from `auth.docker.io/token`, not from the pull quota. Whether a login avoids a lockout
  scoped to an IP is unconfirmed, and the retry covers that case.
- PR #50 stays open on `feature/postcode-setup` until this merges.
