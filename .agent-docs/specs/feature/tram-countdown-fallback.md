# Live tram times from Countdown when TfL's main feed has none

## Problem Statement

The tram card says "No arrivals" all day while trams are running. TfL's Unified API has returned an empty list for every
tram stop since a feed fault TfL reported on 6 August 2026, and TfL has given no date for a fix. TfL's Countdown feed,
which uses a different source, still has live times for the whole network.

## Solution

When the Unified API gives no trams for a tram stop, the dashboard-feed takes that stop's trams from Countdown. The card
looks the same as before the fault. It says "No arrivals" only when both feeds answered and neither has a tram.

## User Stories

1. As a household member, I want the tram card to show live times while TfL's main feed has none, so that I can catch a
   tram.
2. As a household member, I want both directions listed together, soonest first, so that the card reads as it always has.
3. As a household member, I want "No arrivals" only when both feeds answered without a tram, so that I can believe it.
4. As a household member, I want "Unavailable" with the last updated time when no trams were found and either feed
   failed, so that a fault does not look like an empty timetable.
5. As the owner, I want Countdown left alone while the main feed has trams for every tram stop, so that the fallback
   costs nothing once TfL fixes its feed.
6. As the owner, I want at most one Countdown call per Refresh, however many tram stops need it, so that the call budget
   stays small.
7. As the owner, I want a slow, failing or garbled Countdown to affect only the tram stops that needed it, so that rail
   and buses always show.
8. As the owner, I want no new settings, so that upgrading is only a new image.

## Implementation Decisions

- **countdown module (new).** One function takes the HTTP client and the tram stops' NaPTAN ids, and returns each stop's
  predictions, or None on any failure. It returns the tfl module's `Prediction`, so everything after it is unchanged.
- **Request.** `GET https://countdown.api.tfl.gov.uk/interfaces/ura/instant_V1` with `LineName=T1,T2,T3,T4` and
  `ReturnList=StopCode2,LineName,DestinationName,EstimatedTime`. It needs no key, and the TfL app key is
  never sent to it. Asking by line gives every stop in one call; asking by `StopCode2` missed a direction at a stop
  whose two directions share a code.
- **Reply.** One JSON array per line. The first is `[4, version, server time]`. A prediction is
  `[1, stop code, line, destination, epoch milliseconds]`; the fields always come in that order.
- **Matching.** A stop code is a platform's (`9400…1`) and the config holds the station's (`940G…`). A platform belongs
  to the station when its code starts with the station's id with `940G` changed to `9400`. Checked on 30 December 2026
  against every code in a live reply.
- **Name.** Countdown shortens a stop's name ("Fernhill" for "Fernhill Tram Stop"), so its name is not asked for. The
  card's title comes from the StopPoint lookup, as it does while the main feed has no trams.
- **Failure.** The call has 5 seconds, because it follows the stop's own call and the screen waits for both. A timeout,
  an HTTP error, a reply that is not in this form, or a malformed row for a configured stop is a failure: it is logged by
  the error's type, as in the tfl module, and never raises.
- **feed module.** Inside a Refresh, once the stops' Arrivals calls are done, the tram stops with no predictions (an empty
  list or a failed call) are looked up in one Countdown call. This runs alongside the rail calls. Countdown's trams
  are used when there are any. If there are none, the stop is available only when both feeds answered.
- `fetched_at` is taken from the combined result, so it needs no change.
- **Schema and template.** No change of shape. The tram stop's description says where its times and name come from.
- **Docs.** The README's Dashboard feed section and the glossary mention Countdown.

## Testing Decisions

- One seam: `Feed.get("/dashboard.json")` with upstream answered by an `httpx.MockTransport`, as in the stop arrivals
  tests. Scenarios assert on the document and on the calls made, never on internals.
- Stop names, ids and destinations are made up.
- Before the merge, the built code is run once against the live Countdown feed. Done on 31 December 2026: it found trams
  at both stations asked for, and none at a made-up one.

## Out of Scope

- Timetabled trams when there are no live times.
- Countdown for buses.
- Marking on the screen which feed a time came from.
- iBus2 (#96).

## Further Notes

- Countdown keeps a tram for about 30 seconds after its time. It shows as "Due", as a late prediction from the main feed
  does.
- Some timetabled trams are missing from Countdown, and it does not say whether they are cancelled or not tracked.
