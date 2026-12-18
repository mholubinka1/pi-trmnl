"""A picked station's destinations, read from its live board."""

from dataclasses import dataclass
from typing import Any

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


def _tick_group(
    console: Console,
    side: str,
    destinations: list[Destination],
    taken: list[Destination],
) -> tuple[list[Destination], bool]:
    """The board's destinations not in the other direction that the user ticks, and
    whether typed names should follow: when the board is empty, nothing is offered,
    nothing is ticked, or typing names is ticked."""
    if not destinations:
        return [], True
    taken_crs = {item.crs for item in taken}
    offered = [item for item in destinations if item.crs not in taken_crs]
    if not offered:
        other = "A" if side == "B" else "B"
        console.say(
            f"Every destination on the board is in direction {other}: "
            f"type station names for direction {side}."
        )
        return [], True
    items = [f"{item.name} ({item.crs}) x{item.trains}" for item in offered]
    ticked = console.tick(
        f"Direction {side} destinations", [*items, TYPE_NAMES_INSTEAD]
    )
    group = [offered[index] for index in ticked if index < len(offered)]
    return group, not group or len(offered) in ticked


def _ask_group(
    console: Console,
    side: str,
    destinations: list[Destination],
    taken: list[Destination],
    stations: list[RailStation],
) -> list[Destination]:
    """Ask until none of the chosen destinations is already in the other direction.
    Nothing ticked, or "Type station names instead" ticked, adds typed station
    names; an empty board goes straight to them."""
    while True:
        group, typing = _tick_group(console, side, destinations, taken)
        if typing:
            group = _once_each([*group, *_typed_group(console, side, stations)])
        if not group:
            console.say(f"Direction {side} needs at least one station.")
            continue
        taken_crs = {item.crs for item in taken}
        refused = [item for item in group if item.crs in taken_crs]
        if not refused:
            return group
        console.say(f"{refused[0].name} is already in direction A.")


def ask_directions(
    console: Console, destinations: list[Destination], stations: list[RailStation]
) -> list[dict[str, Any]]:
    """Ask which destinations go in each direction, and each one's label."""
    if not destinations:
        console.say(
            "The board has no trains now: type station names for each direction."
        )
    first = _ask_group(console, "A", destinations, [], stations)
    second = _ask_group(console, "B", destinations, first, stations)
    directions = []
    for side, group in zip("AB", (first, second)):
        default = f"Towards {group[0].name}"
        label = console.ask(f"Label for {side} [{default}]: ").strip() or default
        directions.append(
            {"label": label, "destinations": [item.crs for item in group]}
        )
    return directions
