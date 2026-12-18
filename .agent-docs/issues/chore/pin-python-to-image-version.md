> Work complete — PR ready to merge.

# Issues: chore/pin-python-to-image-version

## CI and dev Python follow one pin that matches the image

**GitHub issue**: #57

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5

### What to build

dashboard-feed gets a `.python-version` pin set to the image's Python, 3.15. CI's Lint, Scan and Validate and Run
Tests jobs, and the Check PR Title job, drop their own "3.13" so that uv reads the pin. `requires-python`'s floor and
pylint's `py-version` move to the pinned version, and `uv.lock` is re-locked. A new test fails, naming both versions,
when the pin differs from the Dockerfile's python FROM lines, and the suite stops, naming both, when it runs on any
other Python.

### Acceptance criteria

- [x] Given dashboard-feed's pin says the image's version, when CI's Lint, Run Tests and PR Title jobs run, then each sets up that Python from the pin, with no version in the workflow.
- [x] Given the pin and the Dockerfile's python FROM lines agree, when the suite runs, then the drift test passes.
- [x] Given a Dependabot bump moves the Dockerfile's python but not the pin, when the suite runs, then the drift test fails naming both versions.
- [x] Given the suite runs on a Python other than the pin, when it runs, then the run stops naming both versions (verified by hand on 3.13: no second interpreter can be started portably from the suite).
- [x] Given pyproject.toml, when it's read, then requires-python's floor and pylint's py-version are the pinned version, and uv.lock is locked to it.
- [x] Given this PR, when CI runs, then every job passes on the pinned Python.

---
