# Pin CI and dev Python to the image's version

## Problem Statement

The dashboard-feed image runs Python 3.15 since Dependabot bumped its base image, but CI still tests and lints on
3.13. The Lint, Scan and Validate, Run Tests and Check PR Title jobs each pin "3.13" in their setup-uv step, and
nothing bumps those pins, so the suite no longer runs on the Python that ships. Only the image smoke test touches
3.15. The next Python bump would open the same gap again, silently.

## Solution

dashboard-feed gets one Python pin, `.python-version`, that CI, the PR title check and local uv all read. The
supported floor moves to the shipped version. A test in the suite fails, naming both versions, whenever the pin
and the Dockerfile's base image disagree, so a Dependabot Python bump goes red until the pin moves with it. The
suite stops, naming both, when it runs on any other Python, which proves CI honours the pin.

## User Stories

1. As the maintainer, I want CI to run the tests and lint on the same Python the image ships, so that a
   version-specific break is caught before it is published.
2. As the maintainer, I want one pin that CI, the PR title check and my Mac's uv all read, so that there is no
   second version to forget.
3. As the maintainer, I want the supported Python floor and pylint's target to match what CI tests, so that
   the project claims only what is tested.
4. As the maintainer, I want a Dependabot Python bump to fail CI, naming both versions, until the pin moves with
   it, so that the gap cannot reopen unnoticed.
5. As the maintainer, I want the suite to fail when it runs on a Python other than the pin, so that I know CI
   really uses it.

## Implementation Decisions

- **dashboard-feed's pin.** A new `dashboard-feed/.python-version` holds the major.minor version, `3.15`. uv reads
  it from the project folder for `uv sync` and `uv run`, locally and in CI.
- **Workflows.** The CI workflow's Lint, Scan and Validate and Run Tests jobs, and the PR Title workflow's Check
  PR Title job, drop the `python-version` input from their setup-uv steps. Each runs uv from `dashboard-feed`,
  where uv finds the pin.
- **Project metadata.** In dashboard-feed's `pyproject.toml`, `requires-python` becomes `">=3.15,<4.0"` and
  pylint's `py-version` becomes `"3.15"`. `uv.lock` is re-locked to match.
- **Drift test.** A new test module reads the pin and the Dockerfile's `FROM python:<X.Y>-…` lines, ignoring the
  uv stage. It fails, naming both, when they differ. It also fails when the Dockerfile has no python FROM line.
- **Interpreter check.** The test suite's shared setup stops the run, naming both versions, when `sys.version_info`
  major.minor is not the pin. It runs before anything imports the app, whose newer syntax would otherwise fail to
  parse on an older Python and hide the cause behind a SyntaxError. A missing pin stops the run too, by name.
- No ADR: this is easy to reverse, and ADR 0002 covers the CI job layout, which is unchanged.

## Testing Decisions

- The checks are the tests. Each must fail for the right reason: changing the pin by hand during BDD shows the
  drift test fail and the run stop, each naming both versions, and restoring it shows the suite pass.
- The workflow change is proven by the PR's own CI run, where the interpreter check lets the suite run only if
  setup-uv and uv honour the pin.
- Prior art: `test_call_budget.py` reads a file beside the package through `Path(__file__).parents[1]`.

## Out of Scope

- The other repos' CI (the ADR 0002 rollout).
- Changing the Dockerfile, the base image or Dependabot's configuration.
- Automating the pin bump on Dependabot pull requests.

## Further Notes

The suite and every lint hook were checked on 3.15 before this spec: 224 tests pass, and no hook fails.
