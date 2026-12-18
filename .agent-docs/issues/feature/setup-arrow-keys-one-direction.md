> Work complete — PR ready to merge.

# Issues: feature/setup-arrow-keys-one-direction

## Setup picks from arrow-key lists

**GitHub issue**: #59

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 7, 8, 9, 10, 13

### What to build

Setup's console gains a one-item `choose` and a several-item `tick`. The terminal console draws them with questionary
and turns Ctrl-C into a cancel. Setup lists the nearby stations, a direction's destinations and a typed name's
matches through them instead of typed numbers. Typed station names stay as the fallback. Setup refuses to start
without an interactive terminal. The README's "Set up config.yml" section describes today's prompts and both ways to
run them: from the checkout, or with `docker run -it`.

### Acceptance criteria

- [x] Given active rail stations within 1.5 km of the home postcode, when setup lists them, then they appear nearest first with "Done" last, and choosing one shows its board's destinations.
- [x] Given a station has been added, when the station list is shown again, then that station is no longer in it, and choosing "Done" writes the boards added so far.
- [x] Given 4 stations have been added, when setup would list stations again, then it says the screen fits no more and asks for no more stations.
- [x] Given a board with destinations, when the user ticks some of them for direction A, then those are direction A's destinations.
- [x] Given the destinations list, when the user picks "Type station names instead" or ticks nothing, then setup asks for station names; and given an empty board, setup asks for names without a list.
- [x] Given direction A's destinations are chosen, when direction B's list is shown, then none of A's destinations is in it.
- [x] Given a typed name that matches several stations, when setup lists them, then picking one adds it, and picking "None of these" asks for a name again.
- [x] Given any list is showing, when the user presses Ctrl-C, then setup says "Setup cancelled; nothing written" and the config file is unchanged.
- [x] Given setup is not attached to an interactive terminal, when it is run, then it says it needs one, exits 1, and asks nothing and writes nothing.
- [x] Given the README, when the "Set up config.yml" section is read, then it describes the current prompts, and running setup from the checkout or with `docker run -it`.

---

## A station can have one direction

**GitHub issue**: #60

**Blocked by**: #59

**User stories**: 6, 11, 12

### What to build

A rail station may have one or two directions. The config accepts one or two and checks that a destination belongs to
one direction across every pair. The schema's `minItems` becomes 1. The feed already serves what is configured.
Setup's direction B list starts with "No direction B", and choosing it writes a one-direction board with A's label.
The README says one or two directions and shows a one-direction board.

### Acceptance criteria

- [x] Given direction A is chosen, when direction B's list is shown, then "No direction B" is first, and choosing it writes a board with only direction A and its label.
- [x] Given a config with a one-direction board, when the feed serves /dashboard.json, then that board has exactly one direction and the document passes the schema, whether the board is available or unavailable.
- [x] Given an existing config whose boards each have two directions, when the feed loads it, then it loads unchanged.
- [x] Given a board with no directions, three directions, or one destination in both directions, when the config is loaded, then it is refused.
- [x] Given the README, when the config fields are read, then `boards` says one or two directions and the example includes a one-direction board.

---
