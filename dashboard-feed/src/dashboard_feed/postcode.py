"""Where a postcode is, from postcodes.io."""

from typing import NamedTuple

import httpx

POSTCODES_URL = "https://api.postcodes.io/postcodes"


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
        response = await client.get(f"{POSTCODES_URL}/{postcode}")
        response.raise_for_status()
        result = response.json()["result"]
        return Coordinates(result["latitude"], result["longitude"])
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 404:
            raise PostcodeLookupError("postcode not found") from None
        # Not str(error): httpx fills it with the URL, and so the postcode.
        raise PostcodeLookupError(str(error.response.status_code)) from None
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        raise PostcodeLookupError(type(error).__name__) from None
