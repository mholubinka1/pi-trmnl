# Shared calendar on the dashboard

## Problem Statement

The household's plans and birthdays are not on the dashboard. The calendar strip shows weather only.

## Solution

A new shared Google Calendar is read through its secret iCal address every 15 minutes. dashboard-feed expands
recurring events, including yearly birthdays, into this week's events, adds them to `/dashboard.json`, and the
calendar strip shows them next to each day's weather.

## User Stories

1. As a household member, I want this week's events on the screen under each day, so that we both see what's
   coming.
2. As a household member, I want birthdays (yearly all-day events) to show every year, so that none is missed.
3. As a household member, I want all-day and multi-day events shown on every day they cover, and timed events
   shown with their start time in Europe/London, so that the strip reads correctly across the clock changes.
4. As the operator, I want the secret iCal address only in `config.yml` and never logged, so that the calendar
   stays private.
5. As the operator, I want at most one fetch every 15 minutes and none in the quiet window, so that usage stays
   at a normal calendar-client rate.
6. As a household member, I want a failed calendar fetch to keep the last events, flagged stale, so that the
   strip doesn't empty during a Google outage.
7. As a reviewer, I want the template's CI snapshot to include a busy week, so that overflow in the strip is
   caught.

## Implementation Decisions

- **calendar source module**: same shape as the other sources. It fetches the iCal URL through the shared
  client and parses it with `icalendar` and `recurring-ical-events` over the window from today to today + N
  days (N = the weather `days`). Event summaries only; locations and descriptions are not served.
- **Cache**: 15-minute TTL, stale-on-error, and the quiet window is respected.
- **Config**: the `calendar` block (`ical_url` as a `SecretStr`) becomes required. Its value is redacted in
  logs and in validation errors.
- **Contract**: `calendar` in `dashboard.schema.json` becomes `{days[{date, events[{title, start_time|null,
  all_day}]}], fetched_at, stale}`.
- **Template**: the calendar strip merges `weather.days` and `calendar.days` by date, with a maximum number of
  events per day and a "+N more" line after it.

## Testing Decisions

- The same `/dashboard.json` seam, with an injected Clock and a MockTransport serving a sample `.ics` fixture
  (no real events).
- Scenarios: a birthday recurring across a year boundary, an all-day event, a multi-day event spanning the
  week edge, a weekly repeating event with one exception, a timed event on the March and October clock-change
  days, failure after a success (stale), and the URL never appearing in logs on a validation error.
- Template: a busy-week fixture renders without overflow and shows "+N more".

## Out of Scope

- Writing to the calendar, Google Calendar API or OAuth, or more than one calendar.
- Google's built-in Birthdays calendar (it has no iCal address; birthdays are entered as yearly all-day events).

## Further Notes

- Blocked by: feature/kindle-sync (the last PR in the sequence, per the plan). It technically only needs
  feature/dashboard-screen.
- Before this PR: create the shared calendar, share it with your partner, and put its secret iCal address in
  `config.yml` on the Pi.
