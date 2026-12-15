"""Bus and tram arrivals from the TfL Unified API."""

import asyncio
import datetime
import logging
from dataclasses import dataclass
from typing import Any, Self

import httpx

from dashboard_feed.clock import Clock
from dashboard_feed.config import BusStop

logger = logging.getLogger(__name__)

ARRIVALS_URL = "https://api.tfl.gov.uk/StopPoint/{naptan_id}/Arrivals"
STOP_DEADLINE_SECONDS = 15
STRING_FIELDS = (
    "lineName",
    "destinationName",
    "stationName",
    "platformName",
    "towards",
    "direction",
)
TRAM_DIRECTIONS = ("outbound", "inbound")


@dataclass(frozen=True)
class _Prediction:
    """One TfL prediction, parsed once."""

    expected: datetime.datetime
    route: str
    destination: str
    stop: str
    letter: str
    towards: str
    direction: str

    @classmethod
    def parse(cls, raw: dict[str, Any]) -> Self:
        """Raises on a field the schema would refuse, so the stop's boundary marks
        it unavailable."""
        for field in STRING_FIELDS:
            if not isinstance(raw.get(field), str):
                raise TypeError(f"{field} is not a string")
        return cls(
            expected=datetime.datetime.fromisoformat(raw["expectedArrival"]),
            route=raw["lineName"],
            destination=raw["destinationName"],
            stop=raw["stationName"],
            letter=raw["platformName"],
            towards=raw["towards"],
            direction=raw["direction"],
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


def _entries(
    stop: BusStop, predictions: list[_Prediction], status: str, clock: Clock
) -> list[dict[str, Any]]:
    now = clock.now()
    predictions = sorted(predictions, key=lambda p: p.expected)
    shared = {
        "naptan_id": stop.naptan_id,
        "stop": predictions[0].stop if predictions else None,
        "status": status,
        "fetched_at": now.isoformat(),
    }

    def side(of: list[_Prediction]) -> dict[str, Any]:
        return {
            "towards": of[0].towards if of else None,
            "arrivals": [p.arrival(now) for p in of],
        }

    if not stop.is_tram:
        letter = predictions[0].letter if predictions else None
        return [{**shared, "letter": letter, **side(predictions)}]
    if any(p.direction not in TRAM_DIRECTIONS for p in predictions):
        # Inside fetch_stop's boundary: a tram heading neither way marks the stop
        # unavailable rather than vanishing from both directions.
        raise ValueError("tram direction is neither outbound nor inbound")
    return [
        {
            **shared,
            "direction": direction,
            **side([p for p in predictions if p.direction == direction]),
        }
        for direction in TRAM_DIRECTIONS
    ]


async def fetch_stop(
    client: httpx.AsyncClient, app_key: str, stop: BusStop, clock: Clock
) -> list[dict[str, Any]]:
    """One stop's next arrivals: a bus_stop entry, or for a tram stop an outbound and
    an inbound tram_direction entry. Never raises: a failure gives unavailable
    entries with no arrivals."""
    try:
        async with asyncio.timeout(STOP_DEADLINE_SECONDS):
            response = await client.get(
                ARRIVALS_URL.format(naptan_id=stop.naptan_id),
                headers={"app_key": app_key},
            )
            response.raise_for_status()
            predictions = response.json()
            if not isinstance(predictions, list):
                raise TypeError("arrivals is not a list")
            parsed = [_Prediction.parse(raw) for raw in predictions]
            return _entries(stop, parsed, "available", clock)
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # The boundary: whatever one stop hits must not 500 the whole document.
        reason = type(error).__name__
        if isinstance(error, httpx.HTTPStatusError):
            reason += f" {error.response.status_code}"
        logger.warning("Stop %s unavailable: %s", stop.naptan_id, reason)
        return _entries(stop, [], "unavailable", clock)
