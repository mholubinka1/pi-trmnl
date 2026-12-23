> Work complete — PR ready to merge.

# Issues: feature/remove-sleep-window

## Run the feed and the Kindle the same way all night

**GitHub issue**: #89

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 6

### What to build

Remove the sleep times from the config, the feed's overnight pause and the `asleep` flag, and have `provision` clear the
Kindle's sleep window in Terminus. Each source keeps its refresh cycle, at every hour.

### Acceptance criteria

- [x] Given a refresh at 00:29, when the dashboard is requested at 03:00, then departures, weather, line status and rail news are all fetched again, as they would be by day.
- [x] Given a feed started at 03:00, when the dashboard is requested, then every board and stop shows live data.
- [x] Given config.yml with sleep_start or sleep_end, when the feed starts, then it refuses and names the setting.
- [x] Given a Kindle with a sleep window in Terminus, when provision runs, then both sleep times are cleared, and its refresh rate is still set.
- [x] Given a new config from Setup, when it is written, then its schedule holds only refresh_seconds.
- [x] Given any dashboard document, when it is checked against the schema, then it has no asleep field.
