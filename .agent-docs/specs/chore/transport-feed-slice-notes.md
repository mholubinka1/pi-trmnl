# Carry the live-check notes into slices #12 and #13

> The sleep window, the Quiet window and the `asleep` flag described here have since been removed: see the spec
> `feature/remove-sleep-window.md`.

## Problem Statement

The previous session's handoff ends with notes for two unbuilt transport-feed slices. #12 is the brief cache and quiet window, and #13 is the container on the Pi. The notes live only in that handoff file. Whoever picks up those slices reads the issues file and the GitHub issues, not the handoff, so they would miss them.

## Solution

Copy the notes into the places the next person will look:

- the slices' sections in the transport-feed issues file;
- the matching GitHub issues;
- the transport-feed spec's Further Notes.

Issue #13 gets two new acceptance criteria. Issue #12 gets notes only, because its question is for that slice's own design step to answer.

## User Stories

1. As whoever designs #12, I want the open `fetched_at` question and the 25-row cap in front of me, so that the cache isn't built on an assumption the live check already changed.
2. As whoever builds #13, I want time-zone data in the image and README coverage of setup to be acceptance criteria, so that neither is forgotten.

## Implementation Decisions

- **#12, a note under What to build:** today an unavailable board's `fetched_at` is the time of the failed attempt. With a cache, it should probably be the time of the last successful fetch. This is an open design question, and it may need a schema change, for example for a board that has never succeeded.
- **#12, a second note:** each rail call asks for 25 services (`numRows=25`), the most RDM returns. This was found live and fixed in #30.
- **#13, a new criterion:** the container resolves Europe/London from time-zone data shipped in the image (for example the tzdata package), with no host zoneinfo mounted.
- **#13, a second new criterion:** the README covers `config.yml`, `serve --port` and `find-stop` / `find-station`. For `config.yml` that means copying it from the template, filling in the TfL `app_key`, and putting the RDM Live Departure Board consumer key in `rail.api_key`. The consumer secret is unused.
- **GitHub issues #12 and #13:** their bodies were edited to carry the same text.

## Testing Decisions

There's no code to test. The checks are:

- the issues-file sections for #12 and #13 match the GitHub bodies, ignoring formatting;
- the spec's Further Notes carry the same notes;
- pre-commit passes, markdownlint included.

## Out of Scope

- Answering the `fetched_at` question. That belongs to #12's design step.
- Any change to the schema, the code or the README.

## Further Notes

The PR closes no issue. No GitHub issue is opened for this change.
