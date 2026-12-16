# Copy the feed's config.yml to pi-media without a warning

## Problem Statement

The README's first-time deploy step 3 tells the operator to copy `config.yml` to the feed's config folder on
pi-media with `scp -p`. pi-media is NTFS (ntfs-3g), which refuses to take the preserved mode and times, so scp
prints `scp: remote fsetstat: Permission denied`. The copy succeeds and the file arrives intact, but the warning
looks like a failure in the middle of a deploy. This happened in the first live deploy of the dashboard-feed on
2026-12-16.

## Solution

The README's `config.yml` copy command drops `-p`. Copied that way, the file arrives intact and scp prints
nothing.

## User Stories

1. As the operator, I want the README's command for copying `config.yml` to pi-media to run without a warning,
   so that I can tell at a glance that the deploy step worked.

## Implementation Decisions

- The README's Deploy section, first-time step 3, changes `scp -p config.yml …` to `scp config.yml …`. OpenSSH's
  scp only sets the remote file's mode and times when `-p` is given, which is the call ntfs-3g refuses.
- The existing-Pi list points at "the first-time step 3", so it needs no change of its own.
- The README's deploy-files copy keeps `scp -p`: it writes to the SD card (ext4), where `-p` keeps the scripts
  executable.

## Testing Decisions

- The seam is the README command itself, run from the Mac against pi-desktop's pi-media: it overwrites the
  Pi's `config.yml` with the identical local file, prints nothing, and the sizes match.
- The existing pre-commit hooks (markdownlint, link check) cover the README edit. No code changes, so there is
  no pytest test.

## Out of Scope

- The deploy-files `scp -p` in the README.
- Any code, compose or CI change.

## Further Notes

- Found during the post-merge deploy of #13 (PR #36). A code reviewer predicted the warning before the deploy.
