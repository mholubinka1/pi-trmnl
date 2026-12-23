> Work complete — PR ready to merge.

# Issues: bugfix/find-london-overground-station-restart

## Find a London Overground station when no trains are listed

**GitHub issue**: #85

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5

### What to build

When a card lists no trains, the feed asks TfL whether a London Overground station has that name, so its status and
disruptions show after a restart at night or during a closure.

### Acceptance criteria

- [x] Given no trains listed since the restart and a station TfL finds on the Overground, when the screen's data is fetched, then its status and disruptions show.
- [x] Given no trains listed and no Overground station of that name, when the screen's data is fetched, then the card has no status, no warning is logged, and TfL is not searched again while the card stays empty.
- [x] Given no trains listed and a TfL search that fails, when 15 minutes pass, then it is tried again.
- [x] Given a station found while its card was empty, when only another company's trains are then listed, then the Overground status goes away.
- [x] Given an Overground train has been seen on a card, when the card empties, then the status stays.
