# Keep a stop's identity when nothing is due

> The sleep window, the Quiet window and the `asleep` flag described here have since been removed: see the spec
> `feature/remove-sleep-window.md`.

## Problem Statement

A bus or tram stop's `stop`, `letter` and `towards` in `/dashboard.json` come only from TfL's arrival predictions.
When a stop has nothing due, or its Arrivals call fails, they are null. The screen from #16 then labels a bus row
just "Bus stop" and a tram card "Tram stop … to Outbound", so the household cannot tell which stop the row is for:
late at night or during a disruption, precisely when knowing matters.

## Solution

The dashboard-feed keeps each stop's Stop identity (name, letter and towards; towards per direction for a tram). The
identity comes from the stop's last arrivals that had any. Before any such arrivals, it comes from a one-off TfL
StopPoint lookup, retried each Refresh until it succeeds. When nothing is due or the call fails, the stop's entries
still carry its identity, so the screen names it as usual.

## User Stories

1. As a household member, I want a bus stop that had arrivals and now has none to keep its name, letter and
   towards, so that an empty row still says which stop it is.
2. As a household member, I want a stop whose Arrivals call fails to keep its last known identity alongside
   "Unavailable", so that I know which stop is down.
3. As a household member, I want a bus stop with nothing due since the feed started to show its name, letter and
   towards from a StopPoint lookup, not "Bus stop", so that a quiet stop is named from the first screen.
4. As a household member, I want a tram stop to keep its name, and each tram direction its own towards, from its
   last arrivals, so that a quiet tram card does not fall back to "Tram stop".
5. As a household member, I want a tram stop never seen with arrivals to show its name from the lookup, with
   "to Outbound" or "to Inbound" for a direction whose towards is still unknown, so that the card is named even
   though StopPoint cannot say which way each direction goes.
6. As the owner, I want arrivals to override the looked-up identity whenever they exist, so that the screen always
   matches what TfL's predictions say now.
7. As the owner, I want a failed lookup logged, retried next Refresh, and never to mark the stop unavailable, so
   that a StopPoint outage costs only the label, never the arrivals.
8. As the owner, I want no lookup once a stop has an identity, and none in the Quiet window, so that the call
   budget grows by at most one call per stop at start-up.

## Implementation Decisions

- **tfl module.** A new `StopIdentity` value holds `stop`, `letter` and `towards`, a mapping keyed by tram
  direction (`outbound`/`inbound`), or by `""` for a bus stop. Built from predictions, it takes the earliest
  prediction's `stop` and `letter`, and each side's earliest `towards`. A new `fetch_identity(client, app_key, stop)`
  calls `GET /StopPoint/{naptan_id}` with the `app_key` header (never in the URL), within the same per-stop
  deadline as the Arrivals call. It walks the reply with the stoppoints module's `bus_and_tram_stops`, takes the
  node whose `naptanId` matches the configured id, and reads `commonName`, `stopLetter` (absent → null) and, for a
  bus stop only, `towards()`. Empty strings count as unknown (null). Any failure, including no matching node, is
  logged with the reason's type only, as `fetch_stop` does, and returns None.
- **render_stop** takes the stop's known identity and uses it wherever the predictions it renders give nothing:
  `stop`, `letter`, and each side's `towards`. With predictions present, their values win, as today.
- **feed module.** The Feed keeps one identity per configured stop, in config order, for its lifetime (memory
  only). During a Refresh, the stops with no identity name yet get `fetch_identity` concurrently with every
  Arrivals and board call, so a Refresh takes no longer than it does today. After the Refresh, a stop's identity is
  filled from the lookup (if any succeeded) and then updated from its predictions, if it has any. A lookup only
  fills gaps, so it never blanks a value the arrivals gave. Predictions overwrite per field and per side, keeping a
  side's towards when that side has nothing due, and a known value over an empty one. `render_stop` likewise falls
  back to the identity for an empty prediction value. A Refresh never runs in the Quiet window, so neither does a
  lookup.
- **Schema and template.** No shape change: `stop`, `letter` and `towards` stay nullable, and the bus stop's
  description now says where they come from. The template already prints them when present and falls back to
  "Bus stop" or "Tram stop" and "to Outbound" or "to Inbound" otherwise.
- **Glossary.** "Stop identity" is new in `.agent-docs/context.md`, and "Refresh" now mentions the lookup.

## Testing Decisions

- There is one seam: `Feed.get("/dashboard.json")`, with upstream answered by an `httpx.MockTransport`, as in
  `tests/test_stop_arrivals.py`. Scenarios assert on the document's bus and tram entries, never on Feed internals.
  The document still validates against the schema.
- The mock transport gains a `StopPoint/{id}` route, which checks the `app_key` header the same way as Arrivals.
  New synthetic, anonymised StopPoint fixtures cover the test bus stop ids and the test tram stop, with made-up
  names, letters and towards, in the shape of the existing `stoppoint-490G…` fixtures (a stop pair with child
  stops).
- For the "had arrivals, now none" scenarios, the clock advances past the 60-second cache between two GETs on one
  Feed, and the transport switches each stop's reply in between.
- `tests/test_call_budget.py` counts upstream calls. Its expectations change to allow one lookup per stop
  without an identity at start-up and none after.
- Prior art: `tests/test_stop_arrivals.py` (failing and never-replying stops) and `tests/test_call_budget.py` (an
  advancing clock and call counting).

## Out of Scope

- Keeping identities across restarts.
- Any schema, template or screen change.
- Learning a tram direction's towards from StopPoint, which has no per-direction value.
- Refusing configs with more stops than the screen holds (#66).

## Further Notes

Found in review of #16. See `.agent-docs/specs/feature/dashboard-screen.md`, Screen layout. Closes #67.
