# CI jobs are grouped by kind of failure, with a fast gate first

CI runs as one workflow, `ci.yml` named `CI`. Its jobs are grouped by the kind of failure they catch, not by the
tool they run:

- **Lint, Scan and Validate** (`lint-scan-validate`) is the fast, deterministic gate: linters, formatters, type
  checks, secret and vulnerability scans, and config validation.
- **Run Tests** (`run-tests`) is the long, deterministic test suite.
- **Build Image** (`build-image`) builds, smoke-tests and scans the image. It is bound to the network and talks to
  registries.
- **Render Template** (`render-template`, pi-trmnl only, added in #16) renders the Kindle screen in Chromium and fails
  on a Liquid error or overflow. It is deterministic but needs a browser, so it stays out of Run Tests.
- **Publish Image** (`publish-image`) runs on `main` only and pushes the image.

Run Tests, Render Template and Build Image all wait for the gate, then run in parallel, and Publish Image waits for Run
Tests and Build Image. A lint failure stops a run before the long jobs start. "Re-run failed jobs" re-runs only the
job that failed, so a registry flake re-runs the image job and never the tests.

The PR-title check is its own workflow, `pr-title.yml` named `PR Title`, with one job, `Check PR Title`. Only that
workflow listens for the pull-request `edited` event, so editing a title never re-runs CI. Every job and step has
a name, and job names are short phrases with each word capitalised. Branch protection matches required checks by
these names, so they stay the same in every repo. This is the convention for all of the owner's repos. Other repos
move to it one PR at a time.

## Considered Options

- **Two jobs, Checks then Tests and images, on every push (home-monitoring).** This means fewer VMs and less
  repeated setup. It was rejected because a flaky registry would re-run the tests, and push-only runs give up the
  PR-title check. Push-only was chosen there for a self-hosted runner, which hosted runners don't need.
- **One small job per tool, all in parallel (pi-trmnl before this ADR).** This has the cheapest re-runs and the
  shortest start-to-finish time. It was rejected for the setup repeated in every job, the scattered related checks,
  and the long list of required checks to keep in step.
- **Gate-free parallel jobs.** This is faster from start to finish. It was rejected because a lint failure would
  still spend the long jobs' runner minutes.

## Consequences

- Each job repeats checkout and dependency setup.
- Every Docker Hub pull is made after logging in when the secrets are available. Pull requests from forks get no
  secrets, so their pulls fall back to anonymous.
