> Work complete — PR ready to merge.

# Issues: feature/screen-capacity

## Refuse configs with more boards than the screen holds

**GitHub issue**: #66

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 6, 7, 8

### What to build

Config validation counts Cards (rail directions plus 2 per tram stop) and bus stops (tram stops not counted), and
the feed refuses to start beyond 8 Cards or 5 bus stops, saying the count, the limit and what to drop. The old
4-station and 6-stop caps go. Setup offers only what still fits: stations until 8 Cards are used, direction A only
with 1 Card left, tram stops while 2 Cards are left, and bus stops until 5 are picked.

### Acceptance criteria

- [x] Given rail directions plus 2 per tram stop come to 9, when the feed starts, then it exits 1 logging "config:" with the count, the limit 8 and what to drop.
- [x] Given 6 bus stops (and a tram stop), when the feed starts, then it exits 1 logging "bus_stops:" with the count, the limit 5 and what to drop.
- [x] Given exactly 8 Cards made of 4 one-direction stations, 1 two-direction station and 1 tram stop, plus 5 bus stops, when the feed starts, then it runs.
- [x] Given Setup has 8 Cards of stations, when it would list stations again, then it says the screen fits no more and lists none.
- [x] Given 1 Card left, when the user picks a station, then Setup asks for direction A only, says why, and writes one direction.
- [x] Given fewer than 2 Cards left, when Setup lists stops, then tram stops are not offered and it says why; bus stops still are.
- [x] Given 5 bus stops picked, when Setup lists stops again, then bus stops are not offered and it says why; tram stops still are if 2 Cards are left.
- [x] Given nothing more fits, when Setup would list stops, then it stops and writes what was picked.

---
