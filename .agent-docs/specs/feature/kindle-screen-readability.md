# A Kindle screen that is easier to read

## Problem Statement

A photo of the real Kindle shows a screen that is legible but wastes its space. Disruptions and bus destinations are
cut off beside empty areas. The bin line is easy to miss. The weather contradicts itself: a 0% chance beside "Light
drizzle", a rain chance for hours already gone, and the high and low given twice. Rail names too long for their place
end in an arrow, because the rail font draws "…" as one.

## Solution

- **Bin day** reads "**Waste Collections:** Tue 29 Dec – Paper, Refuse, Food", in larger text.
- **Air** reads "UV 0 · A/Q Moderate · P/C High (grass)", where it is now.
- **Weather** gives the high and low once, and only rain chances that agree with the rest of the row.
- **Buses** fill the gap above them with larger rows, the destination on its own line.
- **Disruptions** wrap into the space left in their column.
- **Rail, tram and bus names** that are cut off end in "…".

## User Stories

1. As the owner, I want bin day to read "Waste Collections:" in bold, then the day, a dash and the bins separated by
   commas, so that I can find and read it at a glance.
2. As the owner, I want the day to read "Today" or "Tomorrow" when it is that close, and otherwise as the weekday and
   date, so that I never have to work out which Tuesday is meant.
3. As the owner, I want UV, air quality and pollen to stay in the header, labelled UV, A/Q and P/C, so that they take
   less room.
4. As the owner, I want the pollen type left out only when the bins need its space, so that a usual collection is never
   cut short.
5. As the owner, I want today's high and low once, beside Today, so that the header is not repeating them.
6. As the owner, I want no rain chance beside Today, so that hours already past do not count against the ones left.
7. As the owner, I want a 0% rain chance left out where drizzle, rain, thunder or snow is forecast, so that a row does
   not contradict itself.
8. As the owner, I want larger bus rows with the destination on a line of its own when there is a gap above them, so
   that destinations are shown whole.
9. As the owner, I want the bus rows kept compact when 7 or 8 cards fill the screen, so that everything still fits.
10. As the owner, I want destinations to read "Ashby or Fernhill", so that they read as English.
11. As the owner, I want each disruption to wrap to an equal share of the lines the column has room for, up to six, so
    that I can read what is closed.
12. As the owner, I want cut-off rail, tram and bus names to end in "…", so that they do not look like directions.
13. As the owner, I want the fullest screen checked for overflow in CI, so that none of this spills off the screen.

## Implementation Decisions

- On the screen, only the template and the fonts stylesheet change; the screen tool's overflow check follows them.
  `/dashboard.json` and its schema stay as they are.
- **Bin day.** The template compares the bin day with the date of `generated_at`. The thresholds sit half a day from
  each boundary, clear of the hour a clock change adds or takes. The line shows only when `bins` is not null, as now.
- **Pollen type.** The air line gives up its space before the bins do. The type is its last item and drops as a whole;
  the level never does. When even that is not enough, the bins end in "…".
- **Rain chance.** The feed still sends the 0%: Open-Meteo works out its chance and its conditions separately, so the
  two can disagree. The template leaves it out when the row's icon is drizzle, rain, thunder or snow.
- **Buses.** The template counts the cards. Six or fewer take three rows of the grid, and the bus panel takes the
  fourth. The bus panel never holds more than 5 stops.
- **Disruptions.** The template works out the lines each entry may have from the rows above the section and the number
  of entries: at least one line, at most six.
- **The screen fonts' "…".** Rail Alphabet draws it as an arrow, and bold Railway runs its dots into a line. The
  stylesheet leaves that one character out of both, so the browser draws it from the next font. The font files do not change.
- **The overflow check** in the screen tool passes over text cut short on purpose from top to bottom, as it already does
  for text cut short sideways.

## Testing Decisions

- Tests render the packaged template from the contract fixtures and look at what the screen shows, never at its markup's
  structure beyond the selectors the existing tests use.
- Wording is tested in `test_dashboard_screen.py`, which reads the rendered text.
- Fit, wrapping, row size and the "…" are tested in `test_dashboard_screenshot.py`, in Chromium at the Kindle's size.
- The header is also checked by hand in the real DejaVu Sans, which is wider than the Mac's fallback font.

## Out of Scope

- A timetable for the trams when TfL's live arrivals are empty: the next piece of work.
- The collection after the next one: the bin reminder publishes only the next.
- Merging disruptions: TfL words the same closure differently for each line.
- Making the bus panel larger still when there are four cards or fewer.
- The calendar (#19, #20).

## Further Notes

This replaces the bin line format of #77, the header's high and low, and the rain chance beside Today of #73.
