"""A picked station's destinations, read from its live board."""

from dataclasses import dataclass
from typing import Any, NamedTuple, cast

import httpx

from dashboard_feed.naptan import RailStation, is_crs
from dashboard_feed.rail import BOARD_ROWS, BOARD_URL
from dashboard_feed.setup._console import Console


@dataclass(frozen=True)
class Destination:
    """A final destination on a board and how many trains go there."""

    crs: str
    name: str
    trains: int


class BoardUnreadable(Exception):
    """Rail Data Marketplace answered with a board of a shape setup does not know."""


def _places(service: Any) -> list[dict[str, str]]:
    """A service's final destinations that have a name and a CRS; the others, and
    a service without any, are left out."""
    places = service.get("destination") if isinstance(service, dict) else None
    if not isinstance(places, list):
        return []
    return [
        place
        for place in places
        if isinstance(place, dict)
        and isinstance(place.get("locationName"), str)
        and isinstance(place.get("crs"), str)
        and is_crs(place["crs"])
    ]


def board_destinations(
    client: httpx.Client, api_key: str, crs: str
) -> list[Destination]:
    """The board's final destinations grouped by CRS, in board order. Raises
    httpx.HTTPError when the board call fails, and BoardUnreadable when the body is
    not a board."""
    response = client.get(
        BOARD_URL.format(crs=crs),
        params={"numRows": BOARD_ROWS},
        headers={"x-apikey": api_key},
    )
    response.raise_for_status()
    try:
        board = response.json()
    except ValueError:
        raise BoardUnreadable from None
    if not isinstance(board, dict):
        raise BoardUnreadable
    services = board.get("trainServices")
    if services is None:
        services = []
    if not isinstance(services, list):
        raise BoardUnreadable
    found: dict[str, Destination] = {}
    for service in services:
        for place in _places(service):
            seen = found.get(place["crs"])
            found[place["crs"]] = Destination(
                place["crs"],
                place["locationName"],
                (seen.trains if seen else 0) + 1,
            )
    return list(found.values())


def _once_each(group: list[Destination]) -> list[Destination]:
    """The group with each CRS kept at its first place only."""
    first: dict[str, Destination] = {}
    for item in group:
        first.setdefault(item.crs, item)
    return list(first.values())


TYPE_NAMES_INSTEAD = "Type station names instead"
NO_DIRECTION_B = "No direction B"
NONE_OF_THESE = "None of these"
MAX_LISTED_MATCHES = 20  # more is a long scroll: ask for more of the name


def _typed_group(
    console: Console, side: str, stations: list[RailStation]
) -> list[Destination]:
    """Ask for station names one at a time, until a blank answer."""
    group: list[Destination] = []
    while name := console.ask(f"Direction {side} station name: ").strip():
        matches: dict[str, Destination] = {}
        for station in stations:
            if not station.is_usable:
                continue
            short = station.short_name
            if name.lower() in short.lower():
                matches.setdefault(station.crs, Destination(station.crs, short, 0))
        found = list(matches.values())
        if not found:
            console.say(f"No rail station matches '{name}'.")
        elif len(found) > MAX_LISTED_MATCHES:
            console.say(f"{len(found)} stations match '{name}': type more of the name.")
        elif len(found) == 1:
            group.append(found[0])
        else:
            items = [f"{match.name} ({match.crs})" for match in found]
            index = console.choose(f"Direction {side} station", [*items, NONE_OF_THESE])
            if index < len(found):
                group.append(found[index])
    return _once_each(group)


class _Ticks(NamedTuple):
    """What _tick_group collected: the ticked destinations, whether typed names
    should follow, and whether a tick list was shown at all."""

    group: list[Destination]
    typing: bool
    listed: bool


def _tick_group(
    console: Console,
    side: str,
    destinations: list[Destination],
    taken: list[Destination],
    optional: bool,
) -> _Ticks | None:
    """The board's destinations not in the other direction that the user ticks, and
    whether typed names should follow: when the board is empty, nothing is offered,
    nothing is ticked, or typing names is ticked. None when direction B is skipped
    by ticking "No direction B", which only B's list offers, first."""
    if not destinations:
        return _Ticks([], True, listed=False)
    taken_crs = {item.crs for item in taken}
    offered = [item for item in destinations if item.crs not in taken_crs]
    if not offered:
        other = "A" if side == "B" else "B"
        console.say(
            f"Every destination on the board is in direction {other}: "
            f"type station names for direction {side}."
        )
        return _Ticks([], True, listed=False)
    items = [f"{item.name} ({item.crs}) x{item.trains}" for item in offered]
    skippable = [NO_DIRECTION_B] if optional else []
    first_item = len(skippable)  # where the destinations start in the list
    while True:
        ticked = console.tick(
            f"Direction {side} destinations", [*skippable, *items, TYPE_NAMES_INSTEAD]
        )
        if not (skippable and 0 in ticked and len(ticked) > 1):
            break
        console.say(f"Tick {NO_DIRECTION_B} on its own to skip direction B.")
    if skippable and 0 in ticked:
        return None
    end = first_item + len(offered)
    group = [
        offered[index - first_item] for index in ticked if first_item <= index < end
    ]
    return _Ticks(group, not group or end in ticked, listed=True)


def _ask_group(
    console: Console,
    side: str,
    destinations: list[Destination],
    taken: list[Destination],
    stations: list[RailStation],
) -> list[Destination] | None:
    """Ask until none of the chosen destinations is already in the other direction.
    Nothing ticked, or "Type station names instead" ticked, adds typed station
    names; an empty board goes straight to them. None when B is skipped: ticking
    "No direction B", or, with no list shown, typing no names."""
    while True:
        optional = side == "B"  # only direction B can be left out
        ticks = _tick_group(console, side, destinations, taken, optional)
        if ticks is None:
            return None
        group, typing, listed = ticks
        skippable = optional and not listed  # no list, so no "No direction B"
        if typing:
            if skippable:
                console.say("Leave the names blank for no direction B.")
            group = _once_each([*group, *_typed_group(console, side, stations)])
        if not group and skippable:
            return None
        if not group:
            console.say(f"Direction {side} needs at least one station.")
            continue
        taken_crs = {item.crs for item in taken}
        refused = [item for item in group if item.crs in taken_crs]
        if not refused:
            return group
        console.say(f"{refused[0].name} is already in direction A.")


def ask_directions(
    console: Console,
    destinations: list[Destination],
    stations: list[RailStation],
    *,
    one_only: bool = False,
) -> list[dict[str, Any]]:
    """Ask which destinations go in each direction, and each one's label; with
    one_only, ask for direction A alone."""
    if not destinations:
        console.say(
            "The board has no trains now: type station names for "
            + ("direction A." if one_only else "each direction.")
        )
    if one_only:
        console.say("The screen has room for one more card: direction A only.")
    # only direction B can be skipped, so A is never None
    first = cast(
        list[Destination], _ask_group(console, "A", destinations, [], stations)
    )
    second = (
        None if one_only else _ask_group(console, "B", destinations, first, stations)
    )
    directions = []
    groups = (first,) if second is None else (first, second)
    for side, group in zip("AB", groups):
        default = f"Towards {group[0].name}"
        label = console.ask(f"Label for {side} [{default}]: ").strip() or default
        directions.append(
            {"label": label, "destinations": [item.crs for item in group]}
        )
    return directions
