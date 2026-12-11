> Work complete — PR ready to merge.

# Issues: chore/ci-pr-titles-codeowners

## CI checks PR titles are Conventional Commits

**GitHub issue**: #23

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 7

### What to build

A `pr-title` job in the checks workflow that runs the pinned conventional-pre-commit hook against the PR
title, passed in as plain text, and re-runs when the title is edited. Dependabot titles its PRs
`chore(deps…): …` or `ci(deps): …` so they pass. After merge, `pr-title` becomes a required check on `main`.

### Acceptance criteria

- [x] Given a PR titled 'update stuff', when CI runs, then pr-title fails.
- [x] Given a PR titled 'chore: add tooling' or 'chore(deps): bump x', when CI runs, then pr-title passes.
- [x] Given a failing title, when it is edited to a conventional one, then pr-title re-runs and passes.
- [x] Given a title containing $(…), backticks and quotes, when pr-title runs, then it is judged as text and nothing in it executes.
- [x] Given a push to main, when checks runs, then pr-title is skipped and the others still run.
- [x] Given Dependabot's config, when it opens PRs, then their titles start 'chore(deps' (uv, docker; scope deps or deps-dev) or 'ci(deps):' (actions).

**After merge** (in the PR's checklist, not a slice criterion): make `pr-title` a required check on `main`.

---

## Code owners for every path

**GitHub issue**: #24

**Blocked by**: None

**User stories**: 6

### What to build

A CODEOWNERS file naming the repo owner for every path, as in home-monitoring, so the active code-owner
ruleset requires the owner's review on PRs others open.

### Acceptance criteria

- [x] Given .github/CODEOWNERS with '* @mholubinka1', when someone else opens a PR, then GitHub requests the owner's review and the code-owner ruleset requires it.

---
