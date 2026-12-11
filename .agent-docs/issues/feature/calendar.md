# Issues: feature/calendar

## Shared calendar events in /dashboard.json

**GitHub issue**: not yet published

**Blocked by**: None

**User stories**: 2, 3, 4, 5, 6

### What to build

The calendar source: fetch the secret iCal URL every 15 minutes (stale-on-error, quiet window respected),
expand recurring events with recurring-ical-events over the strip's days, and serve titles with start times or
all-day flags. The URL is a SecretStr and is never logged.

### Acceptance criteria

- [ ] Given a sample .ics with a yearly birthday, when the window crosses New Year, then the birthday appears on its date.
- [ ] Given a multi-day all-day event spanning the week edge, when the JSON is built, then it appears on every covered day in the window.
- [ ] Given a weekly event with one cancelled occurrence, when the JSON is built, then that day omits it.
- [ ] Given timed events on the March and October clock-change days, when the JSON is built, then start times are correct in Europe/London.
- [ ] Given repeated GETs over 15 minutes, when they complete, then exactly one iCal fetch was made, and none in the quiet window.
- [ ] Given a success followed by a failure, when Terminus GETs /dashboard.json, then the last events are served with stale true.
- [ ] Given an invalid calendar block, when validation fails, then the log does not contain the iCal URL.

---

## Calendar strip on the screen

**GitHub issue**: not yet published

**Blocked by**: Shared calendar events in /dashboard.json

**User stories**: 1, 7

### What to build

The template's calendar strip merges weather and calendar days by date, with a per-day event cap and
a "+N more" line, and the CI snapshot gains a busy-week fixture. Deployed with provision.

### Acceptance criteria

- [ ] Given a normal week fixture, when the template job renders it, then each day shows weather and its events.
- [ ] Given a busy-week fixture, when rendered, then no day overflows and capped days show "+N more".
- [ ] Given the deploy on the Pi with the real calendar configured, when I look at the Kindle, then this week's events show.

---
