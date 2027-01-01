# Keep the feed inside its memory limit

## Problem Statement

dashboard-feed is killed about once a day. Its memory grows until it reaches the container's 128 MB limit, and the kernel kills it. Before each kill it shows as unhealthy, sometimes for hours, although `/dashboard.json` still answers.

The feed does not leak. Linux's memory allocator, glibc's, keeps memory that the feed has already freed. Every 15 minutes the feed downloads National Rail's planned work, a file of megabytes, and parses it on one of eight worker threads. glibc gives threads separate memory pools, and each pool keeps what it once grew to. Over the hours more pools grow.

## Solution

Two settings in the dashboard-feed image tell the allocator to use one pool for all threads and to hand large blocks straight back. The feed's memory then levels off well inside the limit. What the screen shows and how often anything is fetched do not change.

## User Stories

1. As someone glancing at the screen, I want the feed to keep running for days, so that the screen never misses an update because the feed was killed.
2. As the maintainer, I want "unhealthy" to mean that the feed is not answering, so that I can trust it.
3. As the maintainer, I want the settings to travel with the image, so that a normal pull deploys them and going back a version removes them.
4. As the maintainer, I want CI to fail if either setting goes missing, so that the growth cannot quietly return.

## Implementation Decisions

- **Image:** the dashboard-feed Dockerfile's final stage sets `MALLOC_ARENA_MAX=1` and `MALLOC_MMAP_THRESHOLD_=131072`, with a comment saying why. The trailing underscore is part of glibc's name for the second one.
- **Both settings, not one:** in the replay the first alone levelled off at 79 MB and both together at 56 MB. The second alone still grew. Setting the threshold also stops glibc raising it as the feed runs, which is what lets large blocks stay in a pool.
- **In the image, not the compose file:** the compose file would have to be copied to the Pi, and the image run any other way would still have the problem.
- **No change to the Python code:** parsing on one dedicated thread also stopped the growth, but levelled off at 101 MB and needs more code.
- **Trade-off:** threads can briefly wait for each other to allocate memory. The feed answers about one dashboard request a minute, so this does not matter here.
- **No ADR:** the change is two lines and easy to undo.

## Testing Decisions

- **One existing seam:** the image smoke test, which CI runs on the built image through its compose service. A new check reads the environment of the running feed process, so it fails if either setting is missing from the image or lost on the way through compose.
- **Red first:** the check is pushed on its own first, and CI must fail on it before the settings are added.
- **What it does not prove:** the check guards the settings, not their effect. The effect was measured in the replay, and is confirmed by watching the feed on the Pi for 48 hours after the deploy.

## Out of Scope

- Raising the 128 MB limit.
- The health check, which starts a second Python inside the same limit.
- HTTP 429 answers from the rail data service.
- A memory replay in CI.

## Further Notes

- The measurements are in a comment on issue #99. They were made on 1 January 2027 from the deployed image, in temporary containers on the Pi, with made-up departures and a made-up 10 MB planned-work file. The real file's size was not measured, so the trends carry over but not the exact figures.
- The learned trains and the encrypted connections were both ruled out as causes.
