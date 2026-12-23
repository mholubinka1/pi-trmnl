"""Rail departure boards from the National Rail Data Marketplace."""

import asyncio
import datetime
import itertools
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, NamedTuple

import httpx

from dashboard_feed.config import Board
from dashboard_feed.tfl import failure_reason

logger = logging.getLogger(__name__)

BOARD_URL = (
    "https://api1.raildata.org.uk/1010-live-departure-board-dep1_2"
    "/LDBWS/api/20220120/GetDepBoardWithDetails/{crs}"
)
BOARD_ROWS = 25  # RDM's maximum; its default of 10 can leave one direction empty
BOARD_DEADLINE_SECONDS = 15
OVERGROUND_OPERATOR = "LO"  # London Overground's code
_CLOCK = re.compile(r"\d{2}:\d{2}")


class Train(NamedTuple):
    """Where a service on a board started and where it calls next, by name."""

    operator: str  # its code
    origins: frozenset[str]
    later_stops: tuple[str, ...]


@dataclass(frozen=True)
class BoardAnswer:
    """What one station's board said."""

    directions: list[dict[str, Any]]  # in the schema's shape
    location_name: str | None  # the station's name, as the board gives it
    has_overground: bool  # whether London Overground runs any departure on the card
    trains: frozenset[Train]  # every service on the board, whichever way it goes

    @property
    def is_empty(self) -> bool:
        """Whether the card lists no departures."""
        return not any(way["departures"] for way in self.directions)


def _status(service: dict[str, Any]) -> tuple[str, str | None]:
    """The departure's status and, when it runs late, its expected time."""
    etd = str(service.get("etd", ""))
    if service.get("isCancelled") or etd == "Cancelled":
        return "cancelled", None
    if etd == "On time":
        return "on_time", None
    if _CLOCK.fullmatch(etd):
        return "late", etd
    if etd == "Delayed":
        return "delayed", None
    return "no_report", None


def _departure(service: dict[str, Any]) -> dict[str, Any]:
    """A departure in the schema's shape. Raises ValueError on a scheduled time,
    platform or destination the schema would refuse, so the board's boundary marks
    it unavailable."""
    status, expected = _status(service)
    scheduled = service["std"]
    platform = service.get("platform")
    destinations = [place["locationName"] for place in service["destination"]]
    if (
        not isinstance(scheduled, str)
        or not _CLOCK.fullmatch(scheduled)
        or not (platform is None or isinstance(platform, str))
        or not destinations
        or not all(isinstance(name, str) for name in destinations)
    ):
        raise ValueError("departure does not fit the schema")
    return {
        "scheduled": scheduled,
        "expected": expected,
        "platform": platform,
        "destinations": destinations,
        "status": status,
    }


def _calling_points(service: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Where a service calls next, every portion's."""
    for portion in service.get("subsequentCallingPoints") or []:
        yield from portion["callingPoint"]


def _calling_crs(service: dict[str, Any]) -> set[str]:
    return {point["crs"] for point in _calling_points(service)}


def _ways(service: dict[str, Any]) -> Iterator[tuple[str, ...]]:
    """The stops' names on each way a service goes: a train that divides has a portion
    for each, the later ones beginning where it divides."""
    portions = [
        tuple(point["locationName"] for point in portion["callingPoint"])
        for portion in service.get("subsequentCallingPoints") or []
    ] or [()]
    through = portions[0]
    for stops in portions:
        divide = through.index(stops[0]) if stops and stops[0] in through else 0
        yield through[:divide] + stops


def _trains(crs: str, services: list[dict[str, Any]]) -> frozenset[Train]:
    """The trains on crs's board, left out, with a warning, any with a missing or
    malformed name."""
    trains, faulty = set(), 0
    for service in services:
        try:
            operator = service["operatorCode"]
            origins = frozenset(place["locationName"] for place in service["origin"])
            ways = [Train(operator, origins, stops) for stops in _ways(service)]
        except KeyError, TypeError:
            faulty += 1
            continue
        names = itertools.chain(
            (operator, *origins), *(way.later_stops for way in ways)
        )
        if all(isinstance(name, str) for name in names):
            trains.update(ways)
        else:
            faulty += 1
    if faulty:
        logger.warning("Rail board %s: trains not learned from: %d", crs, faulty)
    return frozenset(trains)


def _empty_directions(board: Board) -> list[dict[str, Any]]:
    return [
        {"label": direction.label, "departures": []} for direction in board.directions
    ]


def _split(
    board: Board, services: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], bool]:
    """The departures by direction, and whether London Overground runs any of them."""
    has_overground = False
    directions = _empty_directions(board)
    for service in services:
        calls = _calling_crs(service)
        for direction, out in zip(board.directions, directions):
            if calls & set(direction.destinations):
                out["departures"].append(_departure(service))
                has_overground |= service.get("operatorCode") == OVERGROUND_OPERATOR
                break
    return directions, has_overground


async def fetch_board(
    client: httpx.AsyncClient, api_key: str, board: Board
) -> BoardAnswer | None:
    """One station's departures split by direction, or None on any failure."""
    try:
        async with asyncio.timeout(BOARD_DEADLINE_SECONDS):
            response = await client.get(
                BOARD_URL.format(crs=board.crs),
                params={"numRows": BOARD_ROWS},
                headers={"x-apikey": api_key},
            )
            response.raise_for_status()
            answer = response.json()
            services = answer.get("trainServices")
            if services is None:  # LDBWS leaves the key out when nothing departs
                services = []
            elif not isinstance(services, list):
                raise ValueError("trainServices is not a list")
            name = answer.get("locationName")
            directions, has_overground = _split(board, services)
            return BoardAnswer(
                directions,
                name if isinstance(name, str) else None,
                has_overground,
                _trains(board.crs, services),
            )
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # The boundary: whatever one board hits must not 500 the whole document.
        logger.warning(
            "Rail board %s unavailable: %s", board.crs, failure_reason(error)
        )
        return None


def render_board(
    board: Board,
    directions: list[dict[str, Any]] | None,
    fetched_at: datetime.datetime | None,
) -> dict[str, Any]:
    """A board in the schema's shape; None directions render it unavailable."""
    return {
        "station": board.name,
        "crs": board.crs,
        "status": "available" if directions is not None else "unavailable",
        "fetched_at": fetched_at.isoformat() if fetched_at else None,
        "directions": (
            directions if directions is not None else _empty_directions(board)
        ),
    }
