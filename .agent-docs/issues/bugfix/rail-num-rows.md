> Work complete — PR ready to merge.

# Issues: bugfix/rail-num-rows

## Rail boards request 25 departures from RDM

**GitHub issue**: #29

**Blocked by**: None

**User stories**: 1, 2

### What to build

In the rail module, `fetch_board` sends `numRows=25` on every `GetDepBoardWithDetails` call. 25 is the most RDM returns, and it goes in a `BOARD_ROWS` constant beside `BOARD_URL`. The rail Board tests' fake RDM server refuses any request that asks for a different number, so every rail scenario pins the change. Nothing else about the Board changes.

### Acceptance criteria

- [x] Given a configured rail Board, when the feed fetches its departures, then the request to RDM asks for 25 rows (numRows=25).
- [x] Given the fake RDM server answers boards that ask for 25 rows, when /dashboard.json is fetched, then every existing rail Board scenario still passes unchanged: same direction split, statuses and unavailable handling.

---
