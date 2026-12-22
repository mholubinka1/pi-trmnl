"""Bin day: the next collection, from the bin reminder's JSON."""

import asyncio
import datetime
import logging
import re
from typing import Any

import httpx

from dashboard_feed.clock import within
from dashboard_feed.config import Bins
from dashboard_feed.tfl import failure_reason

logger = logging.getLogger(__name__)

TTL = datetime.timedelta(hours=1)
RETRY_AFTER = datetime.timedelta(minutes=10)  # after a failed call
DEADLINE_SECONDS = 5  # the dashboard waits for this call

# The council's names, as the header shortens them; any other is given in full.
SHORT_NAMES = {
    "Mixed Recycling": "Recycling",
    "Paper & Cardboard": "Paper",
    "Non-Recyclable Refuse": "Refuse",
    "Food Waste": "Food",
    "Garden Waste": "Garden",
}


def _short_name(name: str) -> str:
    """The header's name for a bin. A trailing parenthesis, which lists what goes
    in it, is ignored for the lookup."""
    return SHORT_NAMES.get(re.sub(r"\s*\([^()]*\)$", "", name), name)


def _collection(coming: dict[str, Any] | None) -> dict[str, Any] | None:
    """The answer's next collection as the dashboard gives it; None for none coming."""
    if coming is None:
        return None
    bins = coming["bins"]
    if not isinstance(bins, list) or not bins:
        raise ValueError("a collection with no list of bins")
    if not all(name.strip() for name in bins):
        raise ValueError("a bin with no name")
    names = [_short_name(name) for name in bins]
    date = datetime.date.fromisoformat(coming["date"])
    return {"date": date.isoformat(), "bins": names}


class BinReminder:
    """The bin reminder's last answer. Without a `bins` block it is never asked."""

    def __init__(self, client: httpx.AsyncClient, bins: Bins | None) -> None:
        self._client = client
        self._config = bins
        self._started: datetime.datetime | None = None
        self._wait = TTL
        self._latest: dict[str, Any] | None = None

    def next_collection(self, today: datetime.date) -> dict[str, Any] | None:
        """The last answer's collection, until its date has passed."""
        if self._latest and self._latest["date"] >= today.isoformat():
            return self._latest
        return None

    async def refresh_if_due(self, now: datetime.datetime) -> None:
        """Never raises."""
        if not self._config or (
            self._started and within(self._started, now, self._wait)
        ):
            return
        self._started = now
        try:
            async with asyncio.timeout(DEADLINE_SECONDS):
                response = await self._client.get(self._config.url)
            response.raise_for_status()
            self._latest = _collection(response.json()["next"])
            self._wait = TTL
        # pylint: disable-next=broad-exception-caught
        except Exception as error:  # noqa: BLE001
            # The boundary: a failed call leaves everything else as it is.
            logger.warning("Bin reminder unavailable: %s", failure_reason(error))
            self._wait = RETRY_AFTER
