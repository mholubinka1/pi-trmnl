"""National Rail's own feeds: current disruption from the Disruptions API, and
planned work from Knowledgebase Incidents."""

import asyncio
import datetime
import gzip
import logging
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Self

import httpx
from defusedxml import ElementTree
from pydantic import SecretStr

from dashboard_feed import planned_work
from dashboard_feed.clock import within
from dashboard_feed.config import Rail
from dashboard_feed.line_status import LOOK_AHEAD, parse_moment, service_days
from dashboard_feed.rail import OVERGROUND_OPERATOR, BoardAnswer, Train
from dashboard_feed.tfl import failure_reason

if TYPE_CHECKING:
    # Only the type: parsing goes through defusedxml.
    from xml.etree.ElementTree import Element  # nosec B405

logger = logging.getLogger(__name__)

DISRUPTIONS_URL = (
    "https://api1.raildata.org.uk/1010-disruptions-experience-api-12_1"
    "/stations/disruptions/incidents"
)
KNOWLEDGEBASE_URL = (
    "https://api1.raildata.org.uk/1010-knowlegebase-incidents-xml-feed1_0"
    "/incidents.xml"  # their spelling
)
TTL = datetime.timedelta(minutes=15)
DEADLINE_SECONDS = 5  # departures wait for this call
GZIP_MAGIC = b"\x1f\x8b"
_NS = "{http://nationalrail.co.uk/xml/incident}"
_COMMON_NS = "{http://nationalrail.co.uk/xml/common}"


def _is_for_tfl(operators: frozenset[str]) -> bool:
    """Whether an incident affects London Overground alone, which TfL covers."""
    return operators == {OVERGROUND_OPERATOR}


@dataclass(frozen=True)
class _Incident:
    """One incident from either feed."""

    start: datetime.datetime
    end: datetime.datetime | None  # a live one, and some planned work, has none
    summary: str
    line: str  # the routes it affects
    description: str = ""  # HTML
    operators: frozenset[str] = frozenset()  # their codes

    @classmethod
    def parse_live(cls, raw: dict[str, Any]) -> Self:
        """From the Disruptions API. Raises on a field the schema would refuse or
        that cannot be compared with the clock."""
        summary = raw["summary"]
        if not isinstance(summary, str):
            raise TypeError("summary is not a string")
        routes = (
            planned_work.plain(route["routeDetails"]) for route in raw["affectedRoutes"]
        )
        return cls(
            parse_moment(raw["startDateTime"]),
            None,
            summary,
            ", ".join(filter(None, routes)),
        )

    @classmethod
    def parse_planned(cls, element: Element) -> Self:
        """From the Knowledgebase. Raises on a start that is missing or cannot be
        compared with the clock."""
        validity = f"{_NS}ValidityPeriod/{_COMMON_NS}"
        end = element.findtext(f"{validity}EndTime")
        return cls(
            parse_moment(element.findtext(f"{validity}StartTime") or ""),
            parse_moment(end) if end else None,
            planned_work.plain(element.findtext(f"{_NS}Summary") or ""),
            planned_work.plain_blocks(
                element.findtext(f"{_NS}Affects/{_NS}RoutesAffected") or ""
            ),
            element.findtext(f"{_NS}Description") or "",
            _operators(element),
        )

    def ends(self, now: datetime.datetime) -> datetime.datetime:
        """When it ends; with no end given, it lasts until now, or its start."""
        return self.end or max(self.start, now)


def _operators(element: Element) -> frozenset[str]:
    return frozenset(ref.text or "" for ref in element.iter(f"{_NS}OperatorRef"))


def _is_withdrawn(element: Element) -> bool:
    """Whether an incident is cleared, or its work cancelled."""
    summary = planned_work.plain(element.findtext(f"{_NS}Summary") or "")
    return element.findtext(f"{_NS}ClearedIncident") == "true" or (
        summary.upper().startswith("CANCELLED")
    )


def _parse_planned(document: bytes) -> list[_Incident]:
    """The Knowledgebase's planned work, London Overground's own left out, as is,
    with a warning, any that cannot be read. The document may be gzipped. Raises on
    one that is not a list of incidents."""
    if document.startswith(GZIP_MAGIC):  # not said so, or httpx would have unpacked it
        document = gzip.decompress(document)
    root = ElementTree.fromstring(document)
    if root.tag != f"{_NS}Incidents":
        raise ValueError("not a list of incidents")
    incidents, faulty = [], 0
    for element in root.iter(f"{_NS}PtIncident"):
        if (
            element.findtext(f"{_NS}Planned") != "true"
            or _is_withdrawn(element)
            or _is_for_tfl(_operators(element))
        ):
            continue
        try:
            incidents.append(_Incident.parse_planned(element))
        except ValueError:
            faulty += 1
    if faulty:
        logger.warning("Knowledgebase: faulty incidents skipped: %d", faulty)
    return incidents


def _parse_live(disruptions: list[dict[str, Any]]) -> list[_Incident]:
    """A station's active unplanned incidents, London Overground's own left out, as
    is, with a warning, any that cannot be read."""
    incidents, faulty = [], 0
    for raw in disruptions:
        try:
            operators = frozenset(o["tocCode"] for o in raw["affectedOperators"])
            if (
                raw["status"] == "Active"
                and not raw["isPlanned"]
                and not _is_for_tfl(operators)
            ):
                incidents.append(_Incident.parse_live(raw))
        except KeyError, TypeError, ValueError:
            faulty += 1
    if faulty:
        logger.warning("Disruptions API: faulty incidents skipped: %d", faulty)
    return incidents


def _earliest(
    incidents: list[_Incident], now: datetime.datetime
) -> dict[str, str] | None:
    """The first of the incidents to start, as service days in now's time zone. The
    feeds' order does not settle a tie, as it can change between calls."""
    if not incidents:
        return None
    incident = min(incidents, key=lambda i: (i.start, i.summary, i.line, i.ends(now)))
    first, last = service_days(
        incident.start.astimezone(now.tzinfo),
        incident.ends(now).astimezone(now.tzinfo),
    )
    if not incident.end and incident.start > now:  # all that is known is its first day
        first = last = incident.start.astimezone(now.tzinfo).date()
    return {
        "line": incident.line,
        "from": first.isoformat(),
        "to": last.isoformat(),
        "summary": incident.summary,
    }


class _Source[T]:  # pylint: disable=too-few-public-methods
    """One feed: what it last answered, fetched again once that is TTL old. It is
    empty without a key, and after a failure."""

    def __init__(
        self,
        name: str,
        key: SecretStr | None,
        fetch: Callable[[str], Awaitable[T]],
        empty: T,
    ) -> None:
        self._name = name
        self._key = key
        self._fetch = fetch
        self._empty = empty
        self._started: datetime.datetime | None = None
        self.latest = empty

    async def refresh_if_due(self, now: datetime.datetime) -> None:
        """Never raises."""
        if not self._key or (self._started and within(self._started, now, TTL)):
            return
        self._started = now
        try:
            self.latest = await self._fetch(self._key.get_secret_value())
        # pylint: disable-next=broad-exception-caught
        except Exception as error:  # noqa: BLE001
            # The boundary: a failed call leaves everything else as it is.
            logger.warning("%s unavailable: %s", self._name, failure_reason(error))
            self.latest = self._empty


class NationalRail:
    """What National Rail's feeds say of the rail cards' stations."""

    def __init__(
        self, client: httpx.AsyncClient, rail: Rail, stations: list[str]
    ) -> None:
        self._client = client
        self._stations = stations  # CRS codes, in the boards' order
        self._names: dict[str, str] = {}  # by CRS code, as the boards give them
        self._trains: dict[str, set[Train]] = {}  # by CRS code, every one seen
        # Planned work and how near it comes, by CRS code.
        self._matches: dict[str, list[tuple[_Incident, planned_work.Reach]]] = {}
        self._live: _Source[dict[str, list[_Incident]]] = _Source(
            "Disruptions API", rail.disruptions_api_key, self._fetch_live, {}
        )
        self._planned: _Source[list[_Incident]] = _Source(
            "Knowledgebase", rail.kb_api_key, self._fetch_planned, []
        )

    async def refresh_if_due(
        self, now: datetime.datetime, boards: Sequence[BoardAnswer | None]
    ) -> None:
        """Learn the stations' names and trains from their boards, call each feed
        again once its last answer is TTL old, and match any planned work afresh if
        either changed. Never raises."""
        learned = self._learn(boards)
        if not self._stations:
            return
        planned = self._planned.latest
        await asyncio.gather(
            self._live.refresh_if_due(now), self._planned.refresh_if_due(now)
        )
        if learned or self._planned.latest is not planned:
            stale = learned if self._planned.latest is planned else self._names
            self._matches |= await asyncio.to_thread(self._match, stale)

    def _learn(self, boards: Sequence[BoardAnswer | None]) -> set[str]:
        """The stations that the boards gave a new name or train."""
        learned = set()
        for crs, board in zip(self._stations, boards):
            if not board:
                continue
            if board.location_name and board.location_name != self._names.get(crs):
                self._names[crs] = board.location_name
                learned.add(crs)
            trains = self._trains.setdefault(crs, set())
            if not board.trains <= trains:
                trains |= board.trains
                learned.add(crs)
        return learned

    def _match(
        self, stations: Collection[str]
    ) -> dict[str, list[tuple[_Incident, planned_work.Reach]]]:
        """The planned work of each of the stations whose name is known."""
        matches: dict[str, list[tuple[_Incident, planned_work.Reach]]] = {}
        for crs in self._names.keys() & stations:
            matches[crs] = []
            for incident in self._planned.latest:
                reach = planned_work.affects(
                    incident.summary,
                    incident.description,
                    incident.line,
                    incident.operators,
                    self._names[crs],
                    self._trains.get(crs, set()),
                )
                if reach:
                    matches[crs].append((incident, reach))
        return matches

    async def _get(
        self, url: str, api_key: str, params: dict[str, str] | None = None
    ) -> httpx.Response:
        async with asyncio.timeout(DEADLINE_SECONDS):
            response = await self._client.get(
                url, params=params, headers={"x-apikey": api_key}
            )
            response.raise_for_status()
            return response

    async def _fetch_live(self, api_key: str) -> dict[str, list[_Incident]]:
        """Each station's unplanned incidents."""
        response = await self._get(
            DISRUPTIONS_URL, api_key, {"crsCode": ",".join(self._stations)}
        )
        stations = response.json()
        if not isinstance(stations, list):
            raise TypeError("not a list of stations")
        incidents, faulty = {}, 0
        for station in stations:
            try:
                incidents[station["crsCode"]] = _parse_live(station["disruptions"])
            except KeyError, TypeError:
                faulty += 1
        if faulty:
            logger.warning("Disruptions API: faulty stations skipped: %d", faulty)
        return incidents

    async def _fetch_planned(self, api_key: str) -> list[_Incident]:
        """All planned work, parsed off the event loop: the answer is megabytes."""
        response = await self._get(KNOWLEDGEBASE_URL, api_key)
        return await asyncio.to_thread(_parse_planned, response.content)

    def _planned_for(
        self, crs: str, reach: planned_work.Reach, now: datetime.datetime
    ) -> list[_Incident]:
        """The station's planned work of that reach, not yet over, that starts
        by the end of the last day of LOOK_AHEAD."""
        last_day = now.date() + LOOK_AHEAD
        return [
            incident
            for incident, found in self._matches.get(crs, [])
            if found is reach
            and incident.ends(now) >= now
            and incident.start.astimezone(now.tzinfo).date() <= last_day
        ]

    def card_status(
        self, crs: str, now: datetime.datetime
    ) -> tuple[str | None, dict[str, str] | None, dict[str, str] | None]:
        """A station's state at now: what its card says of the line, the incident to
        list at the station, and its earliest further along. An unplanned one is
        listed before planned work, which may have been under way for months."""
        live = self._live.latest.get(crs, [])
        planned = self._planned_for(crs, planned_work.Reach.AT_STATION, now)
        further = self._planned_for(crs, planned_work.Reach.FURTHER_ALONG, now)
        status = None
        if live:
            status = "Disruption"
        elif any(work.start <= now for work in planned):
            status = "Engineering works"
        return status, _earliest(live or planned, now), _earliest(further, now)
