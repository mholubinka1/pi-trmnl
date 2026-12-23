"""Line status from the TfL Unified API."""

import asyncio
import datetime
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Self
from urllib.parse import quote

import httpx

from dashboard_feed import stoppoints
from dashboard_feed.tfl import failure_reason, get_json

logger = logging.getLogger(__name__)

STATUS_URL = stoppoints.TFL_API + "/Line/{ids}/Status/{start}/to/{end}?detail=true"
SEARCH_URL = stoppoints.TFL_API + "/StopPoint/Search"
TRAM_LINE = "tram"
OVERGROUND = "overground"  # TfL's mode name
LOOK_AHEAD = datetime.timedelta(days=14)
# For one station lookup, or the status call: departures wait for both in turn.
DEADLINE_SECONDS = 5
# TfL's statusSeverity numbers are not in order of severity. Worst first: Closed, Not
# Running, Suspended, Planned Closure, Part Suspended, Part Closed, Part Closure,
# Severe Delays, Bus Service, Reduced Service, Minor Delays.
WORST_FIRST = (1, 16, 2, 4, 3, 11, 5, 6, 8, 7, 9)
# TfL statusSeverity values that are no disruption
GOOD_SERVICE = 10
NO_ISSUES = 18
CLOSED_FOR_THE_NIGHT = 20  # "Service Closed"
SERVICE_DAY_ENDS = datetime.time(4, 30)  # a period ending by then is the day before's
DAY = datetime.timedelta(days=1)

Period = tuple[datetime.datetime, datetime.datetime]


def parse_moment(value: str) -> datetime.datetime:
    """An ISO 8601 moment; raises on one without a zone, or so early that it stands for
    no date and may have no equivalent in another zone. One so late is a year early."""
    moment = datetime.datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError("time has no zone")
    if moment.year < 2000:
        raise ValueError("time is not a real one")
    if moment.year == datetime.MAXYEAR:
        return moment.replace(year=moment.year - 1)
    return moment


def _periods(line_id: str, raw: list[dict[str, str]]) -> Iterator[Period]:
    """A status's validity periods, left out, with a warning, any with a date that
    cannot be read."""
    for period in raw:
        try:
            yield parse_moment(period["fromDate"]), parse_moment(period["toDate"])
        except (KeyError, TypeError, ValueError) as error:
            logger.warning(
                "Line status: a period of %s skipped, %s",
                line_id,
                failure_reason(error),
            )


def _summary(reason: str, line: str) -> str:
    """TfL's reason without the line name it opens with."""
    prefix = rf"^\s*(?:{re.escape(line)}(?: line)?|london tram(?:s|link)):"
    return re.sub(prefix, "", reason, flags=re.IGNORECASE).strip()


def service_days(
    start: datetime.datetime, end: datetime.datetime
) -> tuple[datetime.date, datetime.date]:
    """The first and last days whose service a local period affects: a period
    that ends by SERVICE_DAY_ENDS belongs to the day before."""
    last = end.date() - DAY if end.time() <= SERVICE_DAY_ENDS else end.date()
    return min(start.date(), last), last


def _next_run(
    periods: list[Period], zone: datetime.tzinfo | None
) -> tuple[datetime.date, datetime.date]:
    """The first and last days of the earliest run of consecutive service days
    among periods sorted by start."""
    spans = [service_days(s.astimezone(zone), e.astimezone(zone)) for s, e in periods]
    first, last = spans[0]
    for start, end in spans[1:]:
        if start > last + DAY:
            break
        last = max(last, end)
    return first, last


@dataclass(frozen=True)
class Station:
    """Where a card is on TfL's network."""

    stop_ids: frozenset[str]
    lines: frozenset[str]  # ids of the lines whose status applies to it

    @classmethod
    def tram_stop(cls, naptan_id: str) -> Self:
        """A tram stop: every one is on the one tram line."""
        return cls(frozenset({naptan_id}), frozenset({TRAM_LINE}))


# What a lookup finds when TfL has no London Overground station of the name.
NO_STATION = Station(frozenset(), frozenset())


def _comparable(name: str) -> str:
    """A station's name reduced to what TfL and a departure board agree on."""
    name = name.casefold().removesuffix(" rail station")
    return "".join(character for character in name if character.isalnum())


def _tree(node: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield node
    for child in node.get("children") or []:
        yield from _tree(child)


async def find_station(
    client: httpx.AsyncClient, app_key: str, name: str, *, expected: bool
) -> Station | None:
    """The station TfL calls by name, NO_STATION if it has none on the London
    Overground (with a warning when one is expected), or None on any failure."""
    absent = logging.WARNING if expected else logging.INFO
    try:
        async with asyncio.timeout(DEADLINE_SECONDS):
            found = await get_json(
                client, SEARCH_URL, app_key, {"query": name, "modes": OVERGROUND}
            )
            match = next(
                (
                    m["id"]
                    for m in found["matches"]
                    if _comparable(m["name"]) == _comparable(name)
                ),
                None,
            )
            if match is None:
                logger.log(
                    absent,
                    "Station %s: TfL has no London Overground station of that name",
                    name,
                )
                return NO_STATION
            url = stoppoints.STOPPOINT_URL.format(naptan_id=quote(match, safe=""))
            nodes = list(_tree(await get_json(client, url, app_key)))
            lines = frozenset(
                line
                for node in nodes
                for group in node.get("lineModeGroups") or []
                if group["modeName"] == OVERGROUND
                for line in group["lineIdentifier"]
            )
            if not lines:
                logger.log(
                    absent,
                    "Station %s: TfL lists no London Overground lines there",
                    name,
                )
                return NO_STATION
            return Station(
                frozenset(node["naptanId"] for node in nodes if "naptanId" in node),
                lines,
            )
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # The boundary: a failed lookup leaves the card without a status, to retry.
        logger.warning("Station %s lookup failed: %s", name, failure_reason(error))
        return None


@dataclass(frozen=True)
class Status:
    """One of TfL's statuses for a line that disrupts it."""

    line_id: str
    line: str  # its name
    rank: int  # its place in WORST_FIRST, any other code last; lower is worse
    description: str  # in sentence case
    summary: str
    stops: frozenset[str]  # empty when the whole line is affected
    periods: tuple[Period, ...]

    @classmethod
    def parse(cls, line_id: str, line: str, raw: dict[str, Any]) -> Self:
        """Raises on a field the schema would refuse or that cannot be compared
        with the clock."""
        description = raw["statusSeverityDescription"]
        reason = raw.get("reason") or ""
        if not all(isinstance(value, str) for value in (line, description, reason)):
            raise TypeError("line, description or reason is not a string")
        code = raw["statusSeverity"]
        description = description.capitalize()
        disruption = raw.get("disruption") or {}
        return cls(
            line_id,
            line,
            WORST_FIRST.index(code) if code in WORST_FIRST else len(WORST_FIRST),
            description,
            _summary(reason, line) or description,
            frozenset(s["naptanId"] for s in disruption.get("affectedStops") or []),
            tuple(_periods(line_id, raw["validityPeriods"])),
        )


async def fetch_statuses(
    client: httpx.AsyncClient,
    app_key: str,
    line_ids: set[str],
    today: datetime.date,
) -> list[Status]:
    """The lines' disruptions, from one call (none for no lines); none on any
    failure."""
    if not line_ids:
        return []
    try:
        async with asyncio.timeout(DEADLINE_SECONDS):
            ids = ",".join(quote(line_id, safe="") for line_id in sorted(line_ids))
            end = today + LOOK_AHEAD + DAY  # TfL leaves the end day out
            url = STATUS_URL.format(ids=ids, start=today, end=end)
            return [
                Status.parse(line["id"], line["name"], raw)
                for line in await get_json(client, url, app_key)
                for raw in line["lineStatuses"]
                if raw["statusSeverity"]
                not in (GOOD_SERVICE, NO_ISSUES, CLOSED_FOR_THE_NIGHT)
            ]
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # The boundary: a failed status call leaves the departures as they are.
        logger.warning("Line status unavailable: %s", failure_reason(error))
        return []


def card_status(
    statuses: list[Status],
    station: Station,
    now: datetime.datetime,
) -> tuple[str | None, dict[str, str] | None]:
    """A card's state at now, from the statuses of its station's lines that affect
    one of its stops: what it says of the line, for the worst disruption under way, and the
    earliest disruption not yet over (the worse of two starting together), as
    service days in now's time zone."""
    ahead = sorted(
        (
            (start, end, status)
            for status in statuses
            if status.line_id in station.lines
            and (not status.stops or status.stops & station.stop_ids)
            for start, end in status.periods
            if end >= now
        ),
        # The rest only settles ties, so that TfL's order does not.
        key=lambda f: (f[0], f[2].rank, f[2].summary, f[2].line_id, f[1]),
    )
    if not ahead:
        return None, None
    under_way = [status for start, _, status in ahead if start <= now]
    worst = min(under_way, key=lambda s: s.rank, default=None)
    status = ahead[0][2]
    first, last = _next_run(
        [(start, end) for start, end, found in ahead if found is status], now.tzinfo
    )
    return worst.description if worst else None, {
        "line": status.line,
        "from": first.isoformat(),
        "to": last.isoformat(),
        "summary": status.summary,
    }
