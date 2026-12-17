> Work complete — PR ready to merge.

# Issues: chore/ci-failure-kind-jobs

## CI runs as failure-kind jobs logged in to Docker Hub

**GitHub issue**: #51

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13

### What to build

Restructure CI to ADR 0002's convention. One workflow, `CI` in `ci.yml`, runs four jobs:

- **Lint, Scan and Validate** is the fast gate.
- **Run Tests** and **Build Image** run in parallel once the gate passes.
- **Publish Image** runs on `main` only.

Build Image logs in to Docker Hub before any pull. It falls back to an anonymous pull when no token is available,
and retries registry pulls, but never the vulnerability scan. The PR-title check moves to its own workflow, `PR
Title`, which is the only one that listens for title edits. Every job and step is named. The README's CI paragraph
describes all of this. At merge, `main`'s required checks switch to the new names. Afterwards, `main` is merged into
`feature/postcode-setup` so that PR #50's checks run again.

### Acceptance criteria

- [x] Given a pull request, when CI runs, then 'Lint, Scan and Validate' runs first, and 'Run Tests' and 'Build Image' start only after it passes, in parallel.
- [x] Given a lint failure, when CI runs, then 'Run Tests' and 'Build Image' are skipped.
- [x] Given the Docker Hub secrets are set, when 'Build Image' runs, then its log shows a successful login before the first Docker Hub pull, and a logout at the end.
- [x] Given no Docker Hub token (a fork's PR), when 'Build Image' runs, then it notes the anonymous fallback and still builds.
- [x] Given a Docker Hub pull fails, when 'Build Image' retries, then it tries again up to 3 times, and a trivy vulnerability failure is never retried.
- [x] Given a PR title is edited, when GitHub reports the edit, then only 'PR Title / Check PR Title' re-runs and CI does not.
- [x] Given a non-conventional PR title, when 'Check PR Title' runs, then it fails, and nothing in the title is executed.
- [x] Given a push or a manual run on main, when CI passes, then 'Publish Image' pushes `:<sha>` and `:latest`.
- [x] Given CI's workflow file, when it's read, then every job and step has a name, and the jobs are 'Lint, Scan and Validate', 'Run Tests', 'Build Image' and 'Publish Image' in ci.yml, named 'CI'.
- [x] Given this PR's new checks are green, when it merges, then main requires 'Lint, Scan and Validate', 'Run Tests', 'Build Image' and 'Check PR Title' instead of the old five.
- [x] Given main is merged into feature/postcode-setup, when PR #50's checks run, then they pass.
- [x] Given the README, when the CI paragraph is read, then it names both workflows, the four jobs, the Docker Hub login with its anonymous fallback, and the new required checks.

---
