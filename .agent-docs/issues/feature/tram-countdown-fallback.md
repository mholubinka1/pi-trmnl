> Work complete — PR ready to merge.

# Issues: feature/tram-countdown-fallback

## Live tram times from Countdown when TfL's main feed has none

**GitHub issue**: #93

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 6, 7, 8

### What to build

When TfL's Unified API gives no trams for a tram stop, because its list is empty or its call failed, take the stop's live
times from TfL's Countdown feed, in one keyless call per refresh for every stop that needs it. The card looks the same
as before. "No arrivals" means both feeds answered and neither has a tram.

### Acceptance criteria

- [x] Given the main feed has trams for every tram stop, when the dashboard refreshes, then those are shown and Countdown is not called.
- [x] Given the main feed has none for a tram stop, when the dashboard refreshes, then that stop's Countdown trams are shown, both directions together, soonest first, and other stops' trams are not.
- [x] Given the main feed's call for a tram stop fails, when the dashboard refreshes, then its Countdown trams are shown.
- [x] Given both feeds answer with no trams for the stop, when the dashboard refreshes, then the stop is available with no arrivals.
- [x] Given the main feed's call fails and Countdown has no trams for the stop, when the dashboard refreshes, then the stop is unavailable.
- [x] Given the main feed has no trams and Countdown fails (timeout, HTTP error, HTML or a malformed row), when the dashboard refreshes, then the stop is unavailable with its last updated time, and rail, buses and other tram stops are intact.
- [x] Given two tram stops with none from the main feed, when the dashboard is requested twice within a minute, then one Countdown call serves both stops and both requests.
- [x] Given any call to Countdown, when it is made, then it does not carry the TfL app key.

---
