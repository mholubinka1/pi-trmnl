"""Where a postcode is, from postcodes.io."""

import asyncio
import logging
from typing import NamedTuple

import httpx

POSTCODES_HOST = "api.postcodes.io"
POSTCODES_URL = f"https://{POSTCODES_HOST}/postcodes"
POSTCODE_DEADLINE_SECONDS = 15


def _not_a_postcode_request(record: logging.LogRecord) -> bool:
    """Drop httpx's request line for a lookup: its URL holds the home postcode."""
    return POSTCODES_HOST not in record.getMessage()


logging.getLogger("httpx").addFilter(_not_a_postcode_request)


class Coordinates(NamedTuple):
    """A point on the map, at the precision postcodes.io gives."""

    latitude: float
    longitude: float


class PostcodeLookupError(Exception):
    """A lookup that failed. The message is the cause only, never the postcode or
    the URL, so it is safe to log."""


async def lookup_postcode(client: httpx.AsyncClient, postcode: str) -> Coordinates:
    """The coordinates of a postcode. Raises PostcodeLookupError on any failure."""
    try:
        async with asyncio.timeout(POSTCODE_DEADLINE_SECONDS):
            response = await client.get(f"{POSTCODES_URL}/{postcode}")
            response.raise_for_status()
        result = response.json()["result"]
        latitude, longitude = result["latitude"], result["longitude"]
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 404:
            raise PostcodeLookupError("postcode not found") from None
        # Not str(error): httpx fills it with the URL, and so the postcode.
        raise PostcodeLookupError(str(error.response.status_code)) from None
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        raise PostcodeLookupError(type(error).__name__) from None
    # postcodes.io gives null coordinates for a postcode it knows but cannot place.
    if not all(isinstance(value, (int, float)) for value in (latitude, longitude)):
        raise PostcodeLookupError("no coordinates")
    return Coordinates(latitude, longitude)
