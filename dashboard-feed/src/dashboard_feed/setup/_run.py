"""Ask for a postcode, look it up and write config.yml."""

import asyncio
from pathlib import Path
from typing import Any, cast

import httpx

from dashboard_feed.config import MAX_BOARDS, normalise_postcode
from dashboard_feed.naptan import RailStation, rail_stations
from dashboard_feed.postcode import (
    PostcodeLocation,
    PostcodeLookupError,
    PostcodeNotFound,
    lookup_postcode,
)
from dashboard_feed.setup._console import Console, SetupCancelled
from dashboard_feed.setup._directions import (
    BoardUnreadable,
    ask_directions,
    board_destinations,
)
from dashboard_feed.setup._keys import read_keys
from dashboard_feed.setup._nearby import NearbyStation, nearby_stations
from dashboard_feed.setup._picker import pick_number
from dashboard_feed.setup._writer import write_config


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
    except (SetupCancelled, KeyboardInterrupt):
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


def _say_failed(console: Console, service: str, error: httpx.HTTPError) -> None:
    """Say which service failed and why, in one line. A rejected rail key
    is named; the key itself is never shown."""
    if (
        isinstance(error, httpx.HTTPStatusError)
        and error.response.status_code in {401, 403}
        and service == "Rail Data Marketplace"
    ):
        console.say(
            f"Rail Data Marketplace rejected rail.api_key (HTTP "
            f"{error.response.status_code}); nothing written"
        )
        return
    # str(error) of a status error spans two lines and a timeout's is empty.
    reason = next(iter(str(error).splitlines()), "") or type(error).__name__
    console.say(f"{service} request failed: {reason}; nothing written")


def _pick_boards(
    config: dict[str, Any],
    nearby: list[NearbyStation],
    stations: list[RailStation],
    transport: httpx.BaseTransport | None,
    console: Console,
) -> list[dict[str, Any]] | None:
    """List the nearby stations and build a board for each the user picks, up to
    MAX_BOARDS; None when a board cannot be read."""
    for number, station in enumerate(nearby, start=1):
        console.say(f"{number:>4}. {station.name} ({station.crs}) {station.metres} m")
    if not nearby:
        console.say("No active rail station within 1.5 km.")
    boards: list[dict[str, Any]] = []
    while nearby:
        if len(boards) == MAX_BOARDS:
            console.say(f"The screen fits no more than {MAX_BOARDS} stations.")
            break
        index = pick_number(
            console, "Station number to add, blank when done: ", len(nearby)
        )
        if index is None:
            break
        try:
            with httpx.Client(transport=transport) as client:
                destinations = board_destinations(
                    client, config["rail"]["api_key"], nearby[index].crs
                )
        except httpx.HTTPError as error:
            _say_failed(console, "Rail Data Marketplace", error)
            return None
        except BoardUnreadable:
            console.say(
                "Rail Data Marketplace returned a board setup cannot read; "
                "nothing written"
            )
            return None
        for number, destination in enumerate(destinations, start=1):
            console.say(
                f"{number:>4}. {destination.name} ({destination.crs}) "
                f"x{destination.trains}"
            )
        boards.append(
            {
                "name": nearby[index].name,
                "crs": nearby[index].crs,
                "directions": ask_directions(console, destinations, stations),
            }
        )
    return boards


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
    if missing:
        console.say(f"{missing} is not filled in: set it in {config_file}.")
        return 1
    location = _ask_for_home(transport, console)
    if location is None:
        return 1
    console.say("Downloading NaPTAN rail stations (about 27 MB)...")
    try:
        stations = list(rail_stations(transport))
    except httpx.HTTPError as error:
        _say_failed(console, "NaPTAN", error)
        return 1
    nearby = nearby_stations(stations, location.coordinates)
    boards = _pick_boards(config, nearby, stations, transport, console)
    if boards is None:
        return 1
    backup = write_config(config_file, config, location.postcode, boards)
    console.say(
        f"Wrote {config_file}, keeping the previous file as {backup}. "
        "It has no bus or tram stops yet: add them by hand (see the README)."
    )
    return 0
