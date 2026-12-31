"""Tram arrivals from TfL's Countdown feed, which needs no key."""

import asyncio
import datetime
import json
import logging
from collections.abc import Sequence
from typing import Any

import httpx

from dashboard_feed.tfl import Prediction, failure_reason

logger = logging.getLogger(__name__)

INSTANT_URL = "https://countdown.api.tfl.gov.uk/interfaces/ura/instant_V1"
# One request by line covers every stop. The reply's fields come in Countdown's own
# order, which is the one listed here.
PARAMS = {
    "LineName": "T1,T2,T3,T4",
    "ReturnList": "StopCode2,LineName,DestinationName,EstimatedTime",
}
DEADLINE_SECONDS = 5
VERSION_ROW = 4
PREDICTION_ROW = 1


async def fetch_trams(
    client: httpx.AsyncClient, naptan_ids: Sequence[str]
) -> dict[str, list[Prediction]] | None:
    """Each tram stop's predictions, none for a stop with no tram, or None on any
    failure."""
    try:
        async with asyncio.timeout(DEADLINE_SECONDS):
            response = await client.get(INSTANT_URL, params=PARAMS)
            response.raise_for_status()
        return _by_stop(response.text, naptan_ids)
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # The boundary: Countdown failing must not 500 the whole document.
        logger.warning("Countdown unavailable: %s", failure_reason(error))
        return None


def _by_stop(reply: str, naptan_ids: Sequence[str]) -> dict[str, list[Prediction]]:
    """The reply's predictions for each of the stops; raises if it is not in
    Countdown's form."""
    header, *rows = [json.loads(line) for line in reply.splitlines()]
    first, _, _ = header  # its version and time are not used
    if first != VERSION_ROW:
        raise ValueError("reply does not start with a version row")
    trams: dict[str, list[Prediction]] = {naptan_id: [] for naptan_id in naptan_ids}
    # A station's platforms have codes starting with its id, with 9400 for 940G.
    prefixes = {
        naptan_id.replace("940G", "9400", 1): naptan_id for naptan_id in naptan_ids
    }
    for row in rows:
        kind, code, *_ = row
        if kind != PREDICTION_ROW:
            raise ValueError("row is not a prediction")
        for prefix, naptan_id in prefixes.items():
            if code.startswith(prefix):
                trams[naptan_id].append(_parse(row))
    return trams


def _parse(row: list[Any]) -> Prediction:
    """Raises on a row the schema would refuse. The stop's name is left to its lookup:
    Countdown's is shorter, so the card's title would change with the feed. A tram has
    no letter or towards."""
    _, _, route, destination, milliseconds = row
    if not all(isinstance(value, str) for value in (route, destination)):
        raise TypeError("a name is not a string")
    if isinstance(milliseconds, bool):  # which Python would count as 0 or 1
        raise TypeError("the time is not a number")
    expected = datetime.datetime.fromtimestamp(milliseconds / 1000, datetime.UTC)
    return Prediction(expected, route, destination, stop="", letter="", towards="")
