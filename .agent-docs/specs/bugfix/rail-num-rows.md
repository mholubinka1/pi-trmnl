# Request a full rail board from RDM

## Problem Statement

A rail Board on the screen can show one direction empty even when trains that way are due within a few minutes. dashboard-feed asks the Rail Data Marketplace (RDM) Live Departure Board for a station's departures without saying how many it wants, so RDM returns its default of 10. On 15 December 2026, a live check at London Bridge found those 10 covered about 8 minutes, and nearly all of them went to Charing Cross. dashboard-feed splits that short list between a Board's two directions, so a direction with fewer trains can end up empty.

## Solution

Every rail Board request asks RDM for 25 departures, the most it returns. The same live check found that asking for 30 or 150 also gives 25, which covers about 20 minutes at London Bridge. The direction split then has enough trains to fill both directions at a busy station. Nothing else about the Board changes.

## User Stories

1. As someone glancing at the screen, I want both directions of a busy station to show their next trains, so that an empty direction means no trains are due, not that the list was cut short.
2. As the maintainer, I want the change to leave the `/dashboard.json` contract, the direction split and the failure handling as they are, so that nothing downstream has to change.

## Implementation Decisions

- **rail module:** a module-level `BOARD_ROWS = 25` sits beside `BOARD_URL`. `fetch_board` sends it as the `numRows` query parameter on each `GetDepBoardWithDetails` call.
- **Hard-coded, not configured:** 25 is RDM's cap, and nobody needs a different number, so it doesn't go in `config.yml`.
- **No changes elsewhere:** the schema, config, feed, error handling and logging stay as they are.
- **Payload size:** each response grows from about 10 to about 25 services, with their calling points. That's a few tens of KB per Board, which is fine on the Pi.

## Testing Decisions

- **One existing seam:** the shared fake RDM server in the rail Board tests (`rail_transport`), reached through `Feed` and `/dashboard.json`.
- **The fake enforces it:** the fake server answers 404 to any Board request that doesn't carry `numRows=25`, so that Board comes out `unavailable`. Every existing rail test that expects an available Board therefore pins the fix, and no test inspects the request directly.
- **Mutation check:** remove the parameter and confirm the rail tests go red.

## Out of Scope

- Balancing departures between directions, or making a second call for one direction.
- RDM's time-offset and time-window parameters.
- Limiting how many departures per direction reach the screen. That belongs to rendering.

## Further Notes

- **Live check, 15 December 2026:** the endpoint, the `x-apikey` header and the response field names all matched the synthetic fixtures. This was the first live check of #10.
- **Status values:** only "On time", clock times and "Cancelled" turned up. "Delayed", early times and "Starts here" have still not been seen live.
