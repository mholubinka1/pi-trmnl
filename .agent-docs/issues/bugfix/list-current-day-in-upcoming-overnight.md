> Work complete — PR ready to merge.

# Issues: bugfix/list-current-day-in-upcoming-overnight

## List the current day in Upcoming overnight

**GitHub issue**: #87

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5

### What to build

Between 00:00 and 06:00, Upcoming skips the current day. It should start with that day until Morning begins, and with
the following day from then on. The Today heading and the feed's data do not change.

### Acceptance criteria

- [x] Given 01:59 on a Wednesday, when the screen is rendered, then Upcoming lists Wednesday first and then every later forecast day, and the Today heading shows Wednesday's high and low.
- [x] Given 06:00 or later, up to midnight, when the screen is rendered, then Upcoming starts with the following day.
- [x] Given a forecast of only the current day, when the screen is rendered, then Upcoming lists that day overnight and is left out from 06:00.
- [x] Given no forecast days, when the screen is rendered overnight, then there is no Upcoming heading.
- [x] Given the longest forecast and a full list of disruptions, when the screen is rendered overnight, then the disruptions fit above the time updated.
