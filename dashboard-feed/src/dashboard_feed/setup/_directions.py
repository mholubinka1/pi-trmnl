"""A picked station's destinations, read from its live board."""

from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import TypeAdapter, ValidationError

from dashboard_feed.config import Crs
from dashboard_feed.naptan import RailStation
from dashboard_feed.rail import BOARD_ROWS, BOARD_URL
from dashboard_feed.setup._console import Console
from dashboard_feed.setup._picker import pick_number


@dataclass(frozen=True)
class Destination:
    """A final destination on a board and how many trains go there."""

    crs: str
    name: str
    trains: int


class BoardUnreadable(Exception):
    """Rail Data Marketplace answered with a board of a shape setup does not know."""


_CRS = TypeAdapter(Crs)


def _places(service: Any) -> list[dict[str, str]]:
    """A service's final destinations, each with a CRS and a name, or raise
    BoardUnreadable."""
    places = service.get("destination") if isinstance(service, dict) else None
    if not isinstance(places, list) or not places:
        raise BoardUnreadable
    for place in places:
        if (
            not isinstance(place, dict)
            or not isinstance(place.get("locationName"), str)
            or not isinstance(place.get("crs"), str)
            or not _crs_ok(place["crs"])
        ):
            raise BoardUnreadable
    return places


def _crs_ok(crs: str) -> bool:
    try:
        _CRS.validate_python(crs)
    except ValidationError:
        return False
    return True


def board_destinations(
    client: httpx.Client, api_key: str, crs: str
) -> list[Destination]:
    """The board's final destinations grouped by CRS, in board order. Raises
    httpx.HTTPError when the board call fails."""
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
    services = board.get("trainServices") if isinstance(board, dict) else None
    found: dict[str, Destination] = {}
    for service in services or []:
        for place in _places(service):
            seen = found.get(place["crs"])
            found[place["crs"]] = Destination(
                place["crs"],
                place["locationName"],
                (seen.trains if seen else 0) + 1,
            )
    return list(found.values())


def _typed_group(
    console: Console, side: str, stations: list[RailStation]
) -> list[Destination]:
    """Ask for station names one at a time, until a blank answer."""
    group: list[Destination] = []
    while name := console.ask(f"Direction {side} station name: ").strip():
        matches: dict[str, Destination] = {}
        for station in stations:
            short = station.name.removesuffix(" Rail Station")
            if name.lower() in short.lower():
                matches.setdefault(station.crs, Destination(station.crs, short, 0))
        found = list(matches.values())
        if not found:
            console.say(f"No rail station matches '{name}'.")
        elif len(found) == 1:
            group.append(found[0])
        else:
            for number, match in enumerate(found, start=1):
                console.say(f"{number:>4}. {match.name} ({match.crs})")
            index = pick_number(console, "Station number: ", len(found))
            if index is not None:
                group.append(found[index])
    return group


def _ask_numbers(
    console: Console, prompt: str, destinations: list[Destination]
) -> list[Destination] | None:
    """The destinations numbered in the answer: none when the board is empty or the
    answer blank; None when part of the answer is not a listed number."""
    if not destinations:
        return []
    answer = [part.strip() for part in console.ask(prompt).split(",")]
    answer = [part for part in answer if part]
    if not all(
        part.isdigit() and 1 <= int(part) <= len(destinations) for part in answer
    ):
        console.say(
            f"Enter numbers from 1 to {len(destinations)}, separated by commas."
        )
        return None
    return [destinations[int(part) - 1] for part in answer]


def _ask_group(
    console: Console,
    side: str,
    destinations: list[Destination],
    taken: list[Destination],
    stations: list[RailStation],
) -> list[Destination]:
    """Ask until none of the chosen destinations is already in the other direction.
    An empty board, or a blank answer, falls back to typed station names."""
    while True:
        prompt = f"Direction {side} destinations (numbers, e.g. 1,3): "
        group = _ask_numbers(console, prompt, destinations)
        if group is None:
            continue
        group = group or _typed_group(console, side, stations)
        if not group:
            console.say(f"Direction {side} needs at least one station.")
            continue
        refused = [item for item in group if item in taken]
        if not refused:
            return group
        console.say(f"{refused[0].name} is already in direction A.")


def ask_directions(
    console: Console, destinations: list[Destination], stations: list[RailStation]
) -> list[dict[str, Any]]:
    """Ask which destinations go in each direction, and each one's label."""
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
