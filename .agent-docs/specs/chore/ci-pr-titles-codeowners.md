# Conventional PR titles and code owners for pi-trmnl

## Problem Statement

`main` now only takes squash merges, and the squash commit's title is the PR title. The Conventional
Commits check runs only as a local commit-msg hook, so nothing stops a PR titled "update stuff" from
landing on `main` as a non-conventional commit. Dependabot's default titles ("Bump ruff from 0.17.6 to
0.17.7") would land the same way. The "Require Code Owner Review" ruleset is active but does nothing,
because the repo has no CODEOWNERS file, so PRs opened by others (Dependabot today) merge without the
owner's review.

## Solution

CI fails any PR whose title isn't a Conventional Commit, using the same pinned hook as local commits, and
re-checks it when the title is edited. Once merged, that check is required on `main`. Dependabot titles
its PRs `chore(deps…): …` (Python and Docker, scoped `deps` or `deps-dev`) and `ci(deps): …` (GitHub Actions), so they pass. A
CODEOWNERS file names the owner for every path, as in home-monitoring, so others' PRs need the owner's
review while the owner's own PRs still merge without one.

## User Stories

1. As the repo owner, I want CI to fail a PR whose title isn't a Conventional Commit, so that squash
   merges keep `main`'s history conventional.
2. As the repo owner, I want the title check to use the same rules and pinned version as the local
   commit-msg hook, so that a title passes in CI exactly when it would pass as a commit message.
3. As a contributor, I want the title check to re-run when I edit the PR title, so that fixing the title
   clears the failure without pushing a commit.
4. As the repo owner, I want the title check to treat the title as plain text, so that a crafted title
   (with `$(…)`, backticks or quotes) cannot run code in CI.
5. As the repo owner, I want Dependabot PRs titled `chore(deps…): …` or `ci(deps): …`, so that they pass the
   title check without manual retitling.
6. As the repo owner, I want a CODEOWNERS file naming me for every path, so that the code-owner ruleset
   requires my review on PRs others open.
7. As the repo owner, I want the title check required on `main` once this merges, so that no PR merges
   with a bad title.

## Implementation Decisions

- **checks workflow**: gains a `pr-title` job and the `edited` pull-request event (alongside the default
  opened, reopened and synchronize), so a title edit re-runs it. Accepted trade-off: an edit to the PR
  description also re-runs `lint`, `test` and `compose`, cancelling any run of them still in progress. The job runs only on pull-request events (the
  workflow also runs on pushes to `main`, which have no title), on `ubuntu-24.04-arm`, under the
  workflow's `contents: read`, with SHA-pinned actions.
- **Title check**: the job passes the title to a step through an environment variable, never interpolated
  into the script, writes it to a temporary file and runs the pinned `conventional-pre-commit` hook at the
  commit-msg stage through `uv run pre-commit` in the dashboard-feed project. No new third-party action.
- **Dependabot config**: each update entry gets a `commit-message` prefix with scope: `chore` for `uv` and
  `docker`, `ci` for `github-actions`.
- **CODEOWNERS**: a new file under `.github/` with `* @mholubinka1`, matching home-monitoring.
- **Branch protection** (repo settings, after merge): add `pr-title` to `main`'s required checks.
- Already applied directly and not part of this change: squash-only merges with the PR title and body,
  auto-delete of head branches, required linear history, required conversation resolution.

## Testing Decisions

- Highest seam: this PR's own CI run. The `pr-title` job passes on the PR's conventional title, and
  editing the title re-runs it.
- Second seam: the exact command the job runs, executed locally from throwaway scripts against probe
  titles: "update stuff" rejected; "chore: add tooling" and "chore(deps): bump x" accepted; a title with
  `$(…)` and quotes judged as text without running anything. The workflow shape (job, guard, triggers,
  env-var passing), the Dependabot prefixes and CODEOWNERS are checked statically. As with #7, these
  probes are shown in the PR description and not committed.
- Prior art: #7's throwaway checks for gitleaks and the commit-msg hook.

## Out of Scope

- Checking every commit message in a PR (squash merges make the title the only one that reaches `main`).
- The repo settings listed above, already applied.
- Issue #8 (Pi deploys from a git clone).

## Further Notes

- home-monitoring shows the owner's own PRs merging with no review under the same code-owner ruleset, so
  CODEOWNERS adds review only for other authors.
- Any PR open when the check becomes required needs a conventional title to merge.
