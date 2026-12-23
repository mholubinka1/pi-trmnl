> Work complete — PR ready to merge.

# Issues: feature/kindle-screen-readability

## Make the Kindle screen easier to read

**GitHub issue**: #83

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13

### What to build

The screen template uses its empty space and reads more plainly: a "Waste Collections" line, shorter air labels, weather
that agrees with itself, larger bus rows, wrapped disruptions, and a real "…" on cut-off rail names. The feed's data does
not change.

### Acceptance criteria

- [x] Given a collection a week away, when the screen is rendered, then the header reads "Waste Collections: Tue 29 Dec – Paper, Refuse, Food".
- [x] Given a collection today or tomorrow, clock changes included, when the screen is rendered, then the day reads "Today" or "Tomorrow".
- [x] Given no known collection, when the screen is rendered, then there is no waste line.
- [x] Given a UV index, air quality and pollen, when the screen is rendered, then the header reads "UV 6 · A/Q Moderate · P/C High (grass)".
- [x] Given the fullest header and a usual three-bin collection, when the screen is rendered in the browser, then every bin shows and only the pollen type is dropped.
- [x] Given room for everything, when the screen is rendered in the browser, then the pollen type shows.
- [x] Given a forecast, when the screen is rendered, then today's high and low appear once, beside Today, with no rain chance beside them.
- [x] Given a 0% rain chance with drizzle, rain, thunder or snow, when the screen is rendered, then the row shows no percentage; with any other conditions it shows 0%.
- [x] Given 6 cards or fewer, when the screen is rendered in the browser, then the bus panel fills the gap with larger rows, the destination under the stop's name.
- [x] Given 7 or 8 cards, when the screen is rendered in the browser, then the bus rows are compact, on one line.
- [x] Given a destination of "Ashby Or Fernhill", when the screen is rendered, then it reads "Ashby or Fernhill".
- [x] Given a few long disruptions, when the screen is rendered in the browser, then each wraps to at most six lines and the section stays clear of the time updated.
- [x] Given a rail name too long for its place, when the screen is rendered in the browser, then it ends in "…" and not the rail font's arrow.
- [x] Given the fullest screen the config allows, when the screen is rendered in the browser, then nothing overflows.
