"""Rail departure boards from the National Rail Data Marketplace."""

import logging
import re
from typing import Any

import httpx

from dashboard_feed.clock import Clock
from dashboard_feed.config import Board

logger = logging.getLogger(__name__)

BOARD_URL = (
    "https://api1.raildata.org.uk/1010-live-departure-board-dep1_2"
    "/LDBWS/api/20220120/GetDepBoardWithDetails/{crs}"
)
_CLOCK_TIME = re.compile(r"\d{2}:\d{2}$")


def _status(service: dict[str, Any]) -> tuple[str, str | None]:
    """The departure's status and, when it runs late, its expected time."""
    etd = str(service.get("etd", ""))
    if service.get("isCancelled") or etd == "Cancelled":
        return "cancelled", None
    if etd == "On time":
        return "on_time", None
    if _CLOCK_TIME.match(etd):
        return "late", etd
    if etd == "Delayed":
        return "delayed", None
    return "no_report", None


def _departure(service: dict[str, Any]) -> dict[str, Any]:
    status, expected = _status(service)
    return {
        "scheduled": service["std"],
        "expected": expected,
        "platform": service.get("platform"),
        "destinations": [place["locationName"] for place in service["destination"]],
        "status": status,
    }


def _calling_crs(service: dict[str, Any]) -> set[str]:
    return {
        point["crs"]
        for portion in service.get("subsequentCallingPoints") or []
        for point in portion["callingPoint"]
    }


def _split(board: Board, services: list[dict[str, Any]]) -> list[dict[str, Any]]:
    directions: list[dict[str, Any]] = [
        {"label": direction.label, "departures": []} for direction in board.directions
    ]
    for service in services:
        calls = _calling_crs(service)
        for direction, out in zip(board.directions, directions):
            if calls & set(direction.destinations):
                out["departures"].append(_departure(service))
                break
    return directions


async def fetch_board(
    client: httpx.AsyncClient, api_key: str, board: Board, clock: Clock
) -> dict[str, Any]:
    """One station's board split by direction. Never raises: a failure gives an
    unavailable board with empty directions."""
    services: list[dict[str, Any]] = []
    status = "available"
    try:
        response = await client.get(
            BOARD_URL.format(crs=board.crs), headers={"x-apikey": api_key}
        )
        response.raise_for_status()
        services = response.json().get("trainServices") or []
        directions = _split(board, services)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as error:
        logger.warning("Rail board %s unavailable: %s", board.crs, type(error).__name__)
        status = "unavailable"
        directions = [{"label": d.label, "departures": []} for d in board.directions]
    return {
        "station": board.name,
        "crs": board.crs,
        "status": status,
        "fetched_at": clock.now().isoformat(),
        "directions": directions,
    }
