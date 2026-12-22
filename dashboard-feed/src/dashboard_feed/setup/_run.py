"""Ask for a postcode, pick nearby rail stations and their directions, and write
config.yml."""

import asyncio
from pathlib import Path
from typing import Any, cast

import httpx
from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import ParseError
from pydantic import ValidationError

from dashboard_feed.config import (
    MAX_BUS_STOPS,
    MAX_CARDS,
    TRAM_CARDS,
    BusStop,
    cards,
    normalise_postcode,
    problems,
)
from dashboard_feed.naptan import RailStation, rail_stations
from dashboard_feed.postcode import (
    Coordinates,
    PostcodeLocation,
    PostcodeLookupError,
    PostcodeNotFound,
    lookup_postcode,
)
from dashboard_feed.rail import BOARD_DEADLINE_SECONDS
from dashboard_feed.setup._console import Console, SetupCancelled
from dashboard_feed.setup._directions import (
    BoardUnreadable,
    ask_directions,
    board_destinations,
)
from dashboard_feed.setup._keys import read_keys
from dashboard_feed.setup._nearby import (
    NEARBY_METRES,
    STOP_RADIUS_METRES,
    NearbyStation,
    StopsUnreadable,
    nearby_stations,
    nearby_stops,
)
from dashboard_feed.setup._writer import KEPT_BLOCKS, write_config

DONE = "Done"
_RDM = "Rail Data Marketplace"
_TFL = "TfL"
_KEY_NAMES = {_RDM: "rail.api_key", _TFL: "tfl.app_key"}


async def _locate(
    postcode: str, transport: httpx.BaseTransport | None
) -> PostcodeLocation:
    # shortcut: main's one transport type is the sync one; only a test's MockTransport
    # is passed, and it is both. Upgrade when main takes an async transport too.
    async_transport = cast(httpx.AsyncBaseTransport | None, transport)
    async with httpx.AsyncClient(transport=async_transport) as client:
        return await lookup_postcode(client, postcode)


def run_setup(
    config_file: Path, transport: httpx.BaseTransport | None, console: Console
) -> int:
    """Write config.yml from its keys and a postcode the user enters."""
    console.say(f"Setup writes {config_file}")
    try:
        return _setup(config_file, transport, console)
    except SetupCancelled, KeyboardInterrupt:
        console.say("Setup cancelled; nothing written")
        return 1


def _ask_for_home(
    transport: httpx.BaseTransport | None, console: Console
) -> PostcodeLocation | None:
    """Ask until a postcode is known to postcodes.io; None when the lookup fails."""
    while True:
        postcode = normalise_postcode(console.ask("Home postcode: "))
        if postcode is None:
            console.say(
                "That is not a valid postcode: use a UK postcode such as AB1 2CD."
            )
            continue
        try:
            return asyncio.run(_locate(postcode, transport))
        except PostcodeNotFound:
            console.say("postcodes.io says that postcode was not found.")
        except PostcodeLookupError as error:
            # The message is the cause only, never the postcode.
            console.say(f"postcodes.io request failed: {error}; nothing written")
            return None


def _say_failed(
    console: Console,
    service: str,
    error: httpx.HTTPError,
    outcome: str = "nothing written",
) -> None:
    """Say which service failed and why, in one line, ending in what became of
    setup. A rejected key is named; the key itself is never shown."""
    key = _KEY_NAMES.get(service)
    if (
        key
        and isinstance(error, httpx.HTTPStatusError)
        and error.response.status_code in {401, 403}
    ):
        console.say(
            f"{service} rejected {key} (HTTP {error.response.status_code}); {outcome}"
        )
        return
    # str(error) of a status error spans two lines and a timeout's is empty.
    reason = next(iter(str(error).splitlines()), "") or type(error).__name__
    console.say(f"{service} request failed: {reason}; {outcome}")


def _directions_of(boards: list[dict[str, Any]]) -> int:
    """How many rail directions these boards have."""
    return sum(len(board["directions"]) for board in boards)


def _is_tram(naptan_id: str) -> bool:
    """Whether a NaPTAN id is a tram stop, by the feed's own rule."""
    return BusStop(naptan_id=naptan_id).is_tram


def _pick_boards(
    config: dict[str, Any],
    nearby: list[NearbyStation],
    stations: list[RailStation],
    transport: httpx.BaseTransport | None,
    console: Console,
) -> list[dict[str, Any]] | None:
    """List the nearby stations and build a board for each the user picks, up to
    MAX_CARDS; None when a board cannot be read."""
    if not nearby:
        console.say(f"No active rail station within {NEARBY_METRES / 1000:g} km.")
    boards: list[dict[str, Any]] = []
    remaining = list(nearby)
    with httpx.Client(transport=transport, timeout=BOARD_DEADLINE_SECONDS) as client:
        while remaining:
            used = cards(_directions_of(boards), 0)
            if used >= MAX_CARDS:
                console.say(f"The screen fits no more than {MAX_CARDS} cards.")
                break
            items = [
                f"{station.name} ({station.crs}) {station.metres} m"
                for station in remaining
            ]
            index = console.choose("Station to add", [*items, DONE])
            if index == len(remaining):
                break
            picked = remaining.pop(index)
            try:
                destinations = board_destinations(
                    client, config["rail"]["api_key"], picked.crs
                )
            except httpx.HTTPError as error:
                _say_failed(console, _RDM, error)
                return None
            except BoardUnreadable:
                console.say(
                    f"{_RDM} returned a board setup cannot read; nothing written"
                )
                return None
            boards.append(
                {
                    "name": picked.name,
                    "crs": picked.crs,
                    "directions": ask_directions(
                        console,
                        destinations,
                        stations,
                        one_only=used == MAX_CARDS - 1,
                    ),
                }
            )
    return boards


def _pick_stops(
    config: dict[str, Any],
    home: Coordinates,
    transport: httpx.BaseTransport | None,
    console: Console,
    rail_directions: int,
) -> list[dict[str, str]]:
    """List the bus and tram stops near home and return those the user picks, in
    pick order: up to MAX_BUS_STOPS bus stops, plus tram stops while TRAM_CARDS
    cards are free."""
    try:
        with httpx.Client(
            transport=transport, timeout=BOARD_DEADLINE_SECONDS
        ) as client:
            remaining = nearby_stops(client, config["tfl"]["app_key"], home)
    except httpx.HTTPError as error:
        _say_failed(console, _TFL, error, "no bus or tram stops added")
        return []
    except StopsUnreadable:
        console.say(
            f"{_TFL} returned a response setup cannot read; "
            "no bus or tram stops added"
        )
        return []
    if not remaining:
        console.say(
            f"No bus or tram stop within {STOP_RADIUS_METRES / 1000:g} km: "
            "bus and tram boards need TfL, which covers London only."
        )
    picked: list[dict[str, str]] = []
    said_no_trams = said_no_buses = False
    while remaining:
        trams = sum(_is_tram(stop["naptan_id"]) for stop in picked)
        if cards(rail_directions, trams) > MAX_CARDS - TRAM_CARDS:
            fitting = [stop for stop in remaining if not _is_tram(stop.naptan_id)]
            if len(fitting) < len(remaining) and not said_no_trams:
                console.say("Tram stops are not offered: the screen has no card left.")
                said_no_trams = True
            remaining = fitting
        if len(picked) - trams >= MAX_BUS_STOPS:
            fitting = [stop for stop in remaining if _is_tram(stop.naptan_id)]
            if len(fitting) < len(remaining) and not said_no_buses:
                console.say(f"The screen fits no more than {MAX_BUS_STOPS} bus stops.")
                said_no_buses = True
            remaining = fitting
        if not remaining:
            break
        labels = [stop.label for stop in remaining]
        index = console.choose("Stop to add", [*labels, DONE])
        if index == len(remaining):
            break
        picked.append({"naptan_id": remaining.pop(index).naptan_id})
    return picked


def _read_stations(
    transport: httpx.BaseTransport | None, console: Console
) -> list[RailStation] | None:
    """Every rail station in NaPTAN; None, having said why, when it cannot be read."""
    console.say("Downloading NaPTAN rail stations (about 27 MB)...")
    try:
        return list(rail_stations(transport))
    except httpx.HTTPError as error:
        _say_failed(console, "NaPTAN", error)
    except ParseError, DefusedXmlException:
        console.say("NaPTAN returned a file setup cannot read; nothing written")
    return None


def _config_complaints(
    config_file: Path, missing_key: str | None, config: dict[str, Any]
) -> list[str]:
    """What stops setup before it asks anything: an unfilled key, or a terminus or
    bins block it would have to write back."""
    if missing_key:
        return [f"{missing_key} is not filled in: set it in {config_file}."]
    for name, block in KEPT_BLOCKS.items():
        if config.get(name) is None:
            continue
        try:
            block.model_validate(config[name])
        except ValidationError as error:
            return [
                *problems(error, name),
                f"Fix the {name} block in {config_file}; nothing written.",
            ]
    return []


def _setup(
    config_file: Path, transport: httpx.BaseTransport | None, console: Console
) -> int:
    if not config_file.exists():
        console.say(
            f"{config_file} not found: copy config.yml.template to it and fill in "
            "the keys, then run setup again."
        )
        return 1
    missing, config = read_keys(config_file)
    complaints = _config_complaints(config_file, missing, config)
    if complaints:
        for complaint in complaints:
            console.say(complaint)
        return 1
    location = _ask_for_home(transport, console)
    if location is None:
        return 1
    stations = _read_stations(transport, console)
    if stations is None:
        return 1
    nearby = nearby_stations(stations, location.coordinates)
    boards = _pick_boards(config, nearby, stations, transport, console)
    if boards is None:
        return 1
    stops = _pick_stops(
        config, location.coordinates, transport, console, _directions_of(boards)
    )
    backup = write_config(config_file, config, location.postcode, boards, stops)
    absent = [
        name
        for name, picked in (("stations", boards), ("bus or tram stops", stops))
        if not picked
    ]
    wrote = f"Wrote {config_file}, keeping the previous file as {backup}."
    if absent:
        wrote += (
            f" It has no {', '.join(absent)} yet: add them by hand (see the README)."
        )
    console.say(wrote)
    return 0
