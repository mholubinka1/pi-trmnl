# List the current day in Upcoming overnight

## Problem Statement

Between 00:00 and 06:00, Today shows only the Overnight that ends the previous day, but Upcoming starts with the day
after the current one. The current day has no row. At 01:59 on Wednesday 23 December 2026, Upcoming started with Thursday.

## Solution

Until Morning begins at 06:00, Upcoming starts with the current day. From 06:00 it starts with the following day, as now.
The Today heading keeps showing the current day's high and low throughout.

## User Stories

1. As someone reading the screen overnight, I want Upcoming to start with the day that is about to begin, so that no day
   is missing from the forecast.
2. As someone reading the screen from 06:00 to midnight, I want Upcoming to start with the following day, so that the day
   under way is not listed twice.
3. As someone reading the screen overnight, I want the Today heading to keep the current day's high and low, so that the
   heading does not go back a day.
4. As the operator, I want Upcoming left out when it has no days to list, so that there is no empty heading.
5. As someone reading the screen overnight, I want the travel disruptions to fit below the extra row, so that none is
   drawn over the time updated.

## Implementation Decisions

- Only the dashboard template changes. When the first part of the day the feed sends is Overnight, Upcoming starts with
  the first of the feed's days; otherwise it starts with the second. The feed lists Overnight first only between 00:00
  and 06:00, so 06:00 stays defined in the weather module alone.
- Upcoming then has one row more than it does by day, and every day the feed sends is listed. The room worked out for the
  disruptions counts the rows that Upcoming shows.
- With `days: 1`, Upcoming shows the current day overnight and is left out for the rest of the day.
- The feed, schema, config and Open-Meteo request do not change.
- The note in the weather-parts spec that accepts the heading's overnight behaviour is extended to cover Upcoming.

## Testing Decisions

- The template is rendered from the contract fixtures and read as text, as the existing Today and Upcoming tests do.
- The room for disruptions is checked in the browser, as the existing wrapping test does. No new seam.

## Out of Scope

- The date, bin day and UV index in the header, and the dates of travel disruptions. They follow the calendar day.
- Showing the previous day's high and low overnight. The owner chose to keep the current day's.

## Further Notes

The owner reported this from a photo of the Kindle taken at 01:59 on 2026-12-23.
