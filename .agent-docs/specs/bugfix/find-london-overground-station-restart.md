# Find a London Overground station after a restart with no trains listed

> The sleep window, the Quiet window and the `asleep` flag described here have since been removed: see the spec
> `feature/remove-sleep-window.md`.

## Problem Statement

The feed learns that a station is on the London Overground only from an Overground train on its card, and forgets it on
a restart. After a restart late at night, or during a full closure, the card has no trains, so TfL's disruptions for
that station are missing. A restart on the day of a closure hides the closure itself.

## Solution

When a card lists no trains, the feed asks TfL whether a London Overground station has that name. If one does, its line
status and disruptions show straight away.

## User Stories

1. As someone reading the screen, I want a London Overground station's disruptions to show when no trains are listed
   after a restart, so that I do not miss a closure.
2. As the operator, I want stations that are not on the Overground to be searched for once and without a warning, so
   that the log and TfL are not troubled all night.
3. As someone reading the screen, I want a failed search to be tried again, so that one bad answer does not hide the
   disruptions.
4. As someone reading the screen, I want a card that shows only another company's trains to carry no Overground status,
   so that the news on a card is about its own trains.
5. As someone reading the screen, I want a card that has shown an Overground train to keep its status once its trains
   stop for the night, so that nothing that works today is lost.

## Implementation Decisions

- The feed module looks a station up once its card has listed an Overground train, until TfL finds it, or while its card
  lists no trains at all. It uses the name that the departure board gives, which an empty board still carries.
- The line status module's station lookup tells "TfL has no such station" apart from a failure. For an empty card, the
  first is remembered and not logged as a warning. If an Overground train appears later, the station is looked up again.
- A station found while its card was empty counts only while the card is empty, until an Overground train is seen on it.
- An empty card is one with no departures in its own directions. A failed board is not empty: nothing is known of it.
- The TfL limits stay: status at most every 15 minutes, and no calls in the quiet window.
- The schema and config do not change, and the template changes only for the two headings below.
  ADR 0004's note on this limitation is updated.

## Testing Decisions

- Tests ask for `/dashboard.json` and look at the document, the calls made to TfL and the log, as the existing line
  status tests do. No new seam.

## Out of Scope

- A restart while another company's trains are on the card and no Overground train is. The status still waits for one.
- Saving what the feed learned to disk, and a config setting.
- National Rail's planned work, which is matched by a station's trains.

## Further Notes

Seen on 2026-12-23 after a deploy at 00:44: a card lost its Christmas Day closure until the first train.

The owner added two wording changes to this PR on 2026-12-23. In the header, "Waste Collections" becomes "Next
Collections". The heading "Disruptions" becomes "Travel Disruptions". Nothing else on the screen changes.
