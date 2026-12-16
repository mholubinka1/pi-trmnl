"""Ask for a postcode, look it up and write config.yml."""

import asyncio
from pathlib import Path
from typing import cast

import httpx

from dashboard_feed.config import normalise_postcode
from dashboard_feed.postcode import (
    PostcodeLocation,
    PostcodeLookupError,
    PostcodeNotFound,
    lookup_postcode,
)
from dashboard_feed.setup._console import Console, SetupCancelled
from dashboard_feed.setup._keys import read_keys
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
    backup = write_config(config_file, config, location.postcode)
    console.say(
        f"Wrote {config_file}, keeping the previous file as {backup}. "
        "It has no stations and stops yet: add them by hand (see the README)."
    )
    return 0
