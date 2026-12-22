"""Bus and tram arrivals from the TfL Unified API."""

import asyncio
import datetime
import logging
from dataclasses import dataclass
from typing import Any, Self

import httpx

from dashboard_feed import stoppoints
from dashboard_feed.config import BusStop

logger = logging.getLogger(__name__)

ARRIVALS_URL = stoppoints.TFL_API + "/StopPoint/{naptan_id}/Arrivals"
STOP_DEADLINE_SECONDS = 15
STRING_FIELDS = (
    "lineName",
    "destinationName",
    "stationName",
    "platformName",
    "towards",
)
STALE_AFTER = datetime.timedelta(minutes=2)


@dataclass(frozen=True)
class Prediction:
    """One TfL prediction, parsed once."""

    expected: datetime.datetime
    route: str
    destination: str
    stop: str
    letter: str
    towards: str

    @classmethod
    def parse(cls, raw: dict[str, Any]) -> Self:
        """Raises on a field the schema would refuse, so the stop's boundary marks
        it unavailable."""
        for field in STRING_FIELDS:
            if not isinstance(raw.get(field), str):
                raise TypeError(f"{field} is not a string")
        expected = datetime.datetime.fromisoformat(raw["expectedArrival"])
        if expected.tzinfo is None:
            raise ValueError("expectedArrival has no zone")
        return cls(
            expected=expected,
            route=raw["lineName"],
            destination=raw["destinationName"],
            stop=raw["stationName"],
            letter=raw["platformName"],
            towards=raw["towards"],
        )

    def arrival(self, now: datetime.datetime) -> dict[str, Any]:
        """This prediction in the schema's arrival shape, as seen at now."""
        seconds = (self.expected - now).total_seconds()
        minutes = max(0, int(seconds // 60))
        return {
            "route": self.route,
            "destination": self.destination,
            "minutes": minutes,
            "time": "Due" if seconds < 60 else f"{minutes} min",
        }


@dataclass(frozen=True)
class StopIdentity:
    """What a stop is called, kept for when nothing is due. A tram stop has no
    towards."""

    stop: str | None = None
    letter: str | None = None
    towards: str | None = None

    def filled_from(self, other: StopIdentity) -> Self:
        """This identity with its gaps filled from other; a known value stays."""
        return type(self)(
            self.stop or other.stop,
            self.letter or other.letter,
            self.towards or other.towards,
        )

    def seen(self, stop: BusStop, predictions: list[Prediction]) -> Self:
        """This identity updated from a stop's predictions: values they give win,
        while an empty one keeps the old value."""
        earliest = sorted(predictions, key=lambda p: p.expected)
        if not earliest:
            return self
        towards = next((p.towards for p in earliest if p.towards), self.towards)
        return type(self)(
            earliest[0].stop or self.stop,
            earliest[0].letter or self.letter,
            None if stop.is_tram else towards,
        )


def render_stop(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    stop: BusStop,
    predictions: list[Prediction] | None,
    identity: StopIdentity,
    fetched_at: datetime.datetime | None,
    now: datetime.datetime,
    asleep: bool,
) -> dict[str, Any]:
    """A stop's entry in the schema's shape, as seen at now; None predictions
    render it unavailable. Asleep, an arrival over STALE_AFTER past due is left out,
    since no refresh is coming to replace it."""
    status = "available" if predictions is not None else "unavailable"
    predictions = sorted(predictions or [], key=lambda p: p.expected)
    if asleep:
        predictions = [p for p in predictions if now - p.expected <= STALE_AFTER]
    entry = {
        "naptan_id": stop.naptan_id,
        "stop": (predictions[0].stop if predictions else None) or identity.stop,
        "status": status,
        "fetched_at": fetched_at.isoformat() if fetched_at else None,
        "arrivals": [p.arrival(now) for p in predictions],
    }
    if stop.is_tram:
        return entry
    return {
        **entry,
        "letter": (predictions[0].letter if predictions else None) or identity.letter,
        "towards": (predictions[0].towards if predictions else None)
        or identity.towards,
    }


async def get_json(
    client: httpx.AsyncClient,
    url: str,
    app_key: str,
    params: dict[str, str] | None = None,
) -> Any:
    """The JSON at url within the stop deadline; raises on any failure."""
    async with asyncio.timeout(STOP_DEADLINE_SECONDS):
        response = await client.get(url, params=params, headers={"app_key": app_key})
        response.raise_for_status()
        return response.json()


def failure_reason(error: Exception) -> str:
    """The error's type name, with the status of an HTTP one; never its message,
    which can carry the app key."""
    if isinstance(error, httpx.HTTPStatusError):
        return f"{type(error).__name__} {error.response.status_code}"
    return type(error).__name__


async def fetch_stop(
    client: httpx.AsyncClient, app_key: str, stop: BusStop
) -> list[Prediction] | None:
    """One stop's parsed predictions, or None on any failure."""
    try:
        predictions = await get_json(
            client, ARRIVALS_URL.format(naptan_id=stop.naptan_id), app_key
        )
        if not isinstance(predictions, list):
            raise TypeError("arrivals is not a list")
        return [Prediction.parse(raw) for raw in predictions]
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # The boundary: whatever one stop hits must not 500 the whole document.
        logger.warning("Stop %s unavailable: %s", stop.naptan_id, failure_reason(error))
        return None


async def fetch_identity(
    client: httpx.AsyncClient, app_key: str, stop: BusStop
) -> StopIdentity | None:
    """One stop's identity from its StopPoint lookup, or None on any failure."""
    try:
        tree = await get_json(
            client, stoppoints.STOPPOINT_URL.format(naptan_id=stop.naptan_id), app_key
        )
        node = next(
            (
                n
                for n in stoppoints.bus_and_tram_stops(tree)
                if n["naptanId"] == stop.naptan_id
            ),
            None,
        )
        if node is None:
            raise LookupError("stop is not in its StopPoint tree")
        name, letter = node.get("commonName"), node.get("stopLetter")
        if not all(isinstance(value, str | None) for value in (name, letter)):
            raise TypeError("commonName or stopLetter is not a string")
        heading = None if stop.is_tram else stoppoints.towards(node) or None
        return StopIdentity(name or None, letter or None, heading)
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # The boundary: a failed lookup leaves the stop as it was, to retry.
        logger.warning(
            "Stop %s lookup failed: %s", stop.naptan_id, failure_reason(error)
        )
        return None
