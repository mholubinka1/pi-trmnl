# Issues: feature/kindle-sync

## Kindle fetches at :10 by the server's clock

**GitHub issue**: #18

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 6

### What to build

A pure Lua `next_delay` function plus a patch to the pinned TRMNL KOReader plugin that uses it in place of the
fixed 60 s wait, busted specs run in a CI job, and README steps to install and roll back on the Kindle.

The target second is 30, not 10: the #15 spike measured renders ending 14–19 s after :00. The unit scenarios
below pass the target as an argument and keep their values.

### Acceptance criteria

- [ ] Given a Date header at :04, when next_delay runs with target 10, then it returns 6.
- [ ] Given a Date header at :10.5, when next_delay runs, then it returns about 59.5, never 0.
- [ ] Given a Date header at :59, when next_delay runs, then it returns 11.
- [ ] Given a missing or malformed Date header, when next_delay runs, then it returns 60.
- [ ] Given a fetch during the sleep window, when the patched plugin schedules, then the plugin's sleep behaviour is unchanged.
- [ ] Given a PR, when CI runs, then the busted job runs the specs and fails on any failure.
- [ ] Given the patched plugin on the Kindle, when I watch for an hour, then every redraw lands at :30 to :34 with no drift.

---
