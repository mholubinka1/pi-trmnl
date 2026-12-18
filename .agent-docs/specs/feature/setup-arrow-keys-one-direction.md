# Arrow-key lists in Setup, and one-direction stations

## Problem Statement

Setup's lists are numbered text: the user reads a number off the screen and types it, or types several as `1,3` for a
direction's destinations. That is slow and easy to get wrong. Setup also insists on two directions for every rail
station, but some stations only matter one way (a terminus, or a station the household only ever leaves from towards
town), so the user has to invent a second direction they will never read.

## Solution

Every list in Setup is drawn in the terminal and picked with the arrow keys: Enter picks one item, and Space ticks
several before Enter confirms them. Each station still asks for direction A, but direction B can be skipped, so a
station has one or two directions. The config, `/dashboard.json` and its schema all accept one or two. Configs that
already work keep working. Setup still runs from a checkout with `uv run dashboard-feed setup` and writes the
checkout's `config.yml`, ready to copy to the Pi. It also still runs in the image with `docker run -it`.

## User Stories

1. As the person setting up the screen, I want to move through the nearby rail stations with ↑/↓ and add one with
   Enter, so that I never type a list number.
2. As the person setting up the screen, I want a "Done" entry in the station list, and stations I've added to leave
   the list, so that I can see what is left to add and finish when I choose.
3. As the person setting up the screen, I want Setup to stop offering stations once 4 are added, so that I can't
   pick more than the screen fits.
4. As the person setting up the screen, I want to tick a direction's destinations from the board with Space and
   confirm with Enter, so that picking several destinations is one step.
5. As the person setting up the screen, I want a "Type station names instead" entry in the destinations list, and to
   go straight to typing when the board has no trains, so that I can still name destinations the board doesn't show.
6. As the person setting up the screen, I want "No direction B" as the first choice for direction B, so that a
   station I only travel from one way has a single direction.
7. As the person setting up the screen, I want direction B's list to leave out the destinations already in A, so
   that I cannot put one destination in both directions.
8. As the person setting up the screen, I want a typed name that matches several stations to show them as an arrow
   list with "None of these", so that I pick the right one or type again.
9. As the person setting up the screen, I want Ctrl-C at any list to cancel Setup and write nothing, so that a
   half-finished run never replaces my config.
10. As the person setting up the screen, I want Setup to stop with a clear message before asking anything when it
    isn't attached to a terminal, so that I know to run it with `docker run -it` rather than watch it hang or fail.
11. As the household, I want a station configured with one direction to show on `/dashboard.json` with just that
    direction, so that the screen shows only what we read.
12. As the person running the Pi, I want my existing two-direction `config.yml` to load unchanged, so that upgrading
    the image needs no config edit.
13. As the person setting up the screen, I want to run Setup from my checkout and get `config.yml` at the checkout
    root, with the README describing today's prompts, so that I can build the file on my own machine and copy it to
    the Pi.

## Implementation Decisions

- **Console** (setup's console module) keeps `ask` and `say` and gains two methods:
  - `choose(prompt, items) -> int`: one item, as its index. Every list carries its own exit entry, so there is no
    "nothing chosen".
  - `tick(prompt, items) -> list[int]`: the indexes of the ticked items, possibly empty.
  - `StdioConsole` implements both with questionary's select and checkbox prompts, using the form that raises on
    Ctrl-C, and turns that into `SetupCancelled`, as `ask` already does for end of input. Entries such as "Done",
    "Type station names instead", "No direction B" and "None of these" are ordinary items the caller adds to the
    list, so the console stays generic.
- **Picker** (setup's picker module): `pick_number` and `number_in_range` go. `numbered` goes with them unless a
  plain list printed by `say` still needs it.
- **Setup run** (setup's run module), `_pick_boards`:
  - Uses `choose` over the nearby stations not yet added, with "Done" appended.
  - Stops at `MAX_BOARDS` with today's message.
  - The "already added" message goes, because added stations leave the list.
  - An empty nearby list keeps today's message and asks nothing.
- **Directions** (setup's directions module), `ask_directions`:
  - Direction A uses `tick` over the board's destinations, plus "Type station names instead".
  - Ticking nothing, or picking that entry, falls back to the typed-name prompt. An empty board goes straight to it.
  - Direction B's list starts with "No direction B" and leaves out A's destinations. Choosing "No direction B"
    yields a board with one direction.
  - Several typed-name matches use `choose` with "None of these", which asks for the name again.
  - The duplicate-across-directions refusal stays only for typed names, because the list no longer offers A's
    destinations.
  - A label is asked for each direction that exists.
- **Terminal check**: the `setup` command in `__main__`, when using the default `StdioConsole`, checks that stdin and
  stdout are both terminals. If not, it says "setup needs an interactive terminal: run it in a terminal, or with
  `docker run -it`" and returns 1 before any prompt or network call. Nothing is written.
- **Config** (`config`): `Board.directions` accepts 1 to 2 items. The rule that a destination belongs to one
  direction checks every pair rather than unpacking exactly two.
- **Rail boards** (`rail`): no logic change. It already builds one output direction per configured direction,
  including for unavailable boards.
- **Schema** (`schema/dashboard.schema.json`): a `rail_board`'s `directions` has `minItems` 1, and its description
  says "one or two configured directions".
- **Dependencies**: questionary is added to dashboard-feed's runtime dependencies and to the lock. It brings in
  prompt_toolkit and wcwidth.
- **README**: the "Set up config.yml" section describes today's Setup: postcode, arrow-key station and destination
  lists, optional direction B, run from the checkout or with `docker run -it`. The `boards` bullet says "one or two
  directions". The YAML example adds a one-direction board, and the "writes no stations" wording goes.

## Testing Decisions

- Tests go through the highest seams and observe behaviour: what Setup writes, what it says, and what the feed
  serves.
- **Setup seam**: `main(["setup", ...])` with the test file's `ScriptedConsole`.
  - It gains `choose` and `tick`, scripted by the visible item text ("Done", "No direction B", a station's line,
    a list of destination lines). Tests read like what the user sees.
  - The scripted console fails the test when an answer names an item that is not in the list, so a list that
    wrongly includes or omits an entry is caught.
  - The existing setup tests move from typed numbers to these answers. Tests of number parsing that no longer exist
    are deleted, not ported.
- **Terminal check**: `main(["setup", ...])` with the default console and a non-terminal stdin (pytest's own). It
  asserts the message, exit 1, no request made and the config untouched. The current Ctrl-C/Ctrl-D test through the
  real `input()` patches the terminal check to pass.
- **Feed seam**: the existing `StartFeed` fixture and schema validation in the rail-board tests. A one-direction
  board's `/dashboard.json` validates against the schema and has exactly one direction, both when available and
  when unavailable.
- **Config seam**: `get_settings` accepts one or two directions and refuses zero, three, or a destination in both.
- `StdioConsole`'s two methods are a thin adapter over questionary. Their key handling (arrows, Space, Enter, Ctrl-C)
  is tested by sending keystrokes to the real prompts through prompt_toolkit's pipe input. Drawing is checked by hand
  in a terminal, and with `docker run -it` on the Pi.
- Prior art: `tests/test_setup.py` (`ScriptedConsole`, `upstream_services`), `tests/test_rail_boards.py` (schema
  validation), `tests/test_config.py`.

## Out of Scope

- Bus and tram stops in Setup (#44).
- The screen layout for one- or two-direction boards (#16).
- A non-interactive or scripted Setup.

## Further Notes

- pi-media's `config.yml` is built by running Setup after this lands, either from a checkout and copied over, or with
  `docker run -it` on the Pi. It is never read or printed.
