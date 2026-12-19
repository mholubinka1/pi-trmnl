> Work complete — PR ready to merge.

# Issues: feature/keep-stop-identity

## Keep a stop's identity when nothing is due

**GitHub issue**: #67

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 6, 7, 8

### What to build

The feed keeps each bus and tram stop's Stop identity (name, letter, towards; towards per direction for a tram),
updated from every refresh's predictions and, until a stop has a name, from a StopPoint lookup made alongside its
arrivals. A stop's entries in `/dashboard.json` fall back to that identity wherever its predictions give nothing, so
the screen names a quiet or failing stop instead of showing "Bus stop" or "Tram stop".

### Acceptance criteria

- [x] Given a bus stop that had arrivals at the last refresh and has none now, when the feed refreshes, then its stop, letter and towards keep their last known values.
- [x] Given a bus stop that had arrivals and whose Arrivals call now fails, when the feed refreshes, then it is unavailable and keeps its stop, letter and towards.
- [x] Given a bus stop that has never had arrivals since start-up, when the feed refreshes, then its stop, letter and towards come from its StopPoint lookup, so the screen shows its name and letter, not "Bus stop".
- [x] Given a tram stop that had arrivals both ways and now has none, when the feed refreshes, then both directions keep the stop name and their own towards.
- [x] Given a tram stop never seen with arrivals, when the feed refreshes, then both directions carry the looked-up stop name and a null towards.
- [x] Given a stop whose lookup gave one name and whose arrivals now give another, when the feed refreshes, then the arrivals' values are shown.
- [x] Given a stop whose StopPoint lookup fails, when the feed refreshes, then its arrivals and status are as today, its identity stays null, and the next refresh tries the lookup again.
- [x] Given every stop has an identity, when later refreshes run, then no StopPoint lookup is made.

---
