"""Builds dashboard.json and serves it over HTTP."""

import asyncio
import datetime
import json
import logging
import threading
import time
from collections.abc import Coroutine, Sequence
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import httpx

from dashboard_feed.bins import BinReminder
from dashboard_feed.clock import Clock, LocalClock, within
from dashboard_feed.config import Settings
from dashboard_feed.line_status import (
    NO_STATION,
    Station,
    Status,
    card_status,
    fetch_statuses,
    find_station,
)
from dashboard_feed.national_rail import NationalRail
from dashboard_feed.postcode import Coordinates, PostcodeLookupError, lookup_postcode
from dashboard_feed.rail import BoardAnswer, fetch_board, render_board
from dashboard_feed.tfl import (
    Prediction,
    StopIdentity,
    fetch_identity,
    fetch_stop,
    render_stop,
)
from dashboard_feed.weather import (
    AirQuality,
    fetch_air_quality,
    fetch_forecast,
    render_weather,
)

logger = logging.getLogger(__name__)

CACHE_TTL = datetime.timedelta(seconds=60)
WEATHER_TTL = datetime.timedelta(minutes=10)
LINE_STATUS_TTL = datetime.timedelta(minutes=15)
SETTLE_SECONDS = 5  # how long /fonts/settle holds a request; see Feed.get


@dataclass(frozen=True)
class Response:
    """What the feed answers a GET with."""

    status: int
    body: bytes
    content_type: str
    headers: dict[str, str] = field(default_factory=dict)


FONTS = Path(__file__).parent / "fonts"
# The only files served under /fonts/, which also rules out path traversal.
FONT_TYPES = {
    "britrln_.ttf": "font/ttf",
    "britrdn_.ttf": "font/ttf",
    "Railway.otf": "font/otf",
    "screen.css": "text/css; charset=utf-8",
}


def _at_station(
    station_name: str, disruption: dict[str, str] | None
) -> dict[str, str] | None:
    """A card's disruption as the Travel Disruptions section lists it, if it has one."""
    return {"station": station_name, **disruption} if disruption else None


def _needs_lookup(station: Station | None, board: BoardAnswer) -> bool:
    """Whether to ask TfL for the station of a card with this board. An unknown station
    is asked for when the board shows a London Overground train, or no trains at all. A
    station that TfL did not have is asked for again only when the board shows such a
    train."""
    if station is None:
        return board.has_overground or board.is_empty
    return station == NO_STATION and board.has_overground


@dataclass(frozen=True)
class _Round:
    """One refresh's results; None where the call failed."""

    started: datetime.datetime
    boards: list[BoardAnswer | None]  # in config order
    stops: list[list[Prediction] | None]  # in config order

    def fresh_at(self, now: datetime.datetime) -> bool:
        """Whether now is within the TTL of the refresh's start. A clock set back
        past the start counts as stale."""
        return within(self.started, now, CACHE_TTL)


class Feed:  # pylint: disable=too-many-instance-attributes
    """Owns an HTTP client on a dedicated event-loop thread and answers GETs."""

    def __init__(
        self,
        settings: Settings,
        clock: Clock,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._clock = LocalClock(clock, settings.timezone)
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._client = httpx.AsyncClient(transport=transport, timeout=10)
        self._board_success: list[datetime.datetime | None] = [None] * len(
            settings.boards
        )
        self._stop_success: list[datetime.datetime | None] = [None] * len(
            settings.bus_stops
        )
        self._identities = [StopIdentity() for _ in settings.bus_stops]
        self._coordinates: Coordinates | None = None
        self._forecast: dict[str, Any] | None = None
        self._forecast_success: datetime.datetime | None = None
        self._weather_started: datetime.datetime | None = None
        self._forecast_stale = False
        self._air = AirQuality()
        self._stations: list[Station | None] = [None] * len(settings.boards)
        # Each board's answer that decides whether its station counts: the latest to show
        # a London Overground train or, until one does, the latest of all.
        self._evidence: list[BoardAnswer | None] = [None] * len(settings.boards)
        self._statuses: list[Status] = []
        self._line_status_started: datetime.datetime | None = None
        self._national_rail = NationalRail(
            self._client, settings.rail, [board.crs for board in settings.boards]
        )
        self._bin_reminder = BinReminder(self._client, settings.bins)
        self._lock = asyncio.Lock()
        self._latest: _Round | None = None

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            self._run(self._client.aclose())
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join()
            self._loop.close()

    def _run[T](self, coroutine: Coroutine[Any, Any, T]) -> T:
        return asyncio.run_coroutine_threadsafe(coroutine, self._loop).result()

    def get(self, path: str) -> Response:
        """Answer a GET for path."""
        if path == "/health":
            return Response(200, b"OK", "text/plain")
        if path == "/fonts/settle":
            # The screen keeps this request open until its fonts are drawn, so
            # Terminus, which photographs once the network is quiet, waits for them.
            # Only this request's thread sleeps: no lock is held.
            time.sleep(SETTLE_SECONDS)
            return Response(
                204,
                b"",
                "text/plain",
                {"Cache-Control": "no-store", "Access-Control-Allow-Origin": "*"},
            )
        name = path.removeprefix("/fonts/")
        if name != path and name in FONT_TYPES:
            return Response(
                200,
                (FONTS / name).read_bytes(),
                FONT_TYPES[name],
                {"Access-Control-Allow-Origin": "*"},
            )
        if path != "/dashboard.json":
            return Response(404, b"not found", "text/plain")
        body = json.dumps(self._run(self._dashboard())).encode()
        return Response(200, body, "application/json")

    def _is_quiet(self, now: datetime.datetime) -> bool:
        return self._settings.schedule.is_quiet(now.time())

    async def _dashboard(self) -> dict[str, Any]:
        async with self._lock:  # re-check freshness once we hold it
            now = self._clock.now()
            asleep = self._is_quiet(now)
            if asleep:
                # Never call upstream asleep; with nothing fetched yet, every board
                # and stop is a placeholder.
                latest = self._latest or _Round(
                    now,
                    [None] * len(self._settings.boards),
                    [None] * len(self._settings.bus_stops),
                )
            else:
                _, latest, _ = await asyncio.gather(
                    self._refresh_weather_if_due(now),
                    self._refresh_transport(now),
                    self._bin_reminder.refresh_if_due(now),
                )
                # Show what the refreshes found as of when they finished.
                now = self._clock.now()
                asleep = self._is_quiet(now)
            return self._render(now, latest, asleep)

    async def _refresh_weather_if_due(self, now: datetime.datetime) -> None:
        weather = self._settings.weather
        started = self._weather_started
        if started and within(started, now, WEATHER_TTL):
            return
        self._weather_started = now
        await self._locate_home_if_unknown()
        # The lookup takes time, in which the quiet window can begin; the TTL runs from
        # the calls below.
        now = self._clock.now()
        if self._is_quiet(now):
            return
        self._weather_started = now
        forecast, air = None, AirQuality()
        if self._coordinates is not None:
            forecast, air = await asyncio.gather(
                fetch_forecast(
                    self._client,
                    self._coordinates,
                    weather.days,
                    self._settings.timezone,
                ),
                fetch_air_quality(
                    self._client, self._coordinates, self._settings.timezone
                ),
            )
        self._air = air
        if forecast is not None:
            self._forecast, self._forecast_success = forecast, now
        # Stale when this fetch failed but an earlier one left a forecast to show.
        self._forecast_stale = forecast is None and self._forecast is not None

    async def _locate_home_if_unknown(self) -> None:
        if self._coordinates is not None:
            return
        try:
            location = await lookup_postcode(
                self._client, self._settings.weather.postcode
            )
            self._coordinates = location.coordinates
        except PostcodeLookupError as error:
            logger.warning("Postcode lookup failed: %s", error)

    async def _refresh_transport(self, now: datetime.datetime) -> _Round:
        """The departures round, then line status and National Rail's feeds, each if
        due."""
        latest = await self._refresh_round_if_due(now)
        await asyncio.gather(
            self._refresh_line_status_if_due(),
            self._refresh_national_rail_if_due(latest),
        )
        return latest

    async def _refresh_national_rail_if_due(self, latest: _Round) -> None:
        now = self._clock.now()  # the round took time: the quiet window may have begun
        if not self._is_quiet(now):
            await self._national_rail.refresh_if_due(now, latest.boards)

    async def _refresh_line_status_if_due(self) -> None:
        # The clock is read again before the lookups and before the status call: the
        # calls before each take time, in which the quiet window can begin. A lookup
        # under way finishes.
        now = self._clock.now()
        started = self._line_status_started
        if self._is_quiet(now) or (started and within(started, now, LINE_STATUS_TTL)):
            return
        app_key = self._settings.tfl.app_key.get_secret_value()
        starts_ttl = await self._learn_stations(app_key)
        now = self._clock.now()
        if self._is_quiet(now):
            return
        stations = [station for station in self._stations if station] + [
            Station.tram_stop(stop.naptan_id)
            for stop in self._settings.bus_stops
            if stop.is_tram
        ]
        lines = {line for station in stations for line in station.lines}
        # The TTL runs from a TfL call. With no line to ask about, the next refresh tries
        # again if no lookup was made, or if all the lookups found was that empty cards'
        # stations are not on the Overground: another card may yet need one.
        if starts_ttl or lines:
            self._line_status_started = now
        self._statuses = await fetch_statuses(self._client, app_key, lines, now.date())

    async def _learn_stations(self, app_key: str) -> bool:
        """Look up each station that needs it; whether that starts the TTL. It does
        not if all it found is that empty cards' stations are not on the Overground."""
        wanted = {
            index: (board, board.location_name)
            for index, (station, board) in enumerate(
                zip(self._stations, self._evidence)
            )
            if board and board.location_name and _needs_lookup(station, board)
        }
        found = await asyncio.gather(
            *(
                find_station(self._client, app_key, name, expected=board.has_overground)
                for board, name in wanted.values()
            )
        )
        for index, station in zip(wanted, found):
            self._stations[index] = station
        return any(
            board.has_overground or station != NO_STATION
            for (board, _), station in zip(wanted.values(), found)
        )

    async def _refresh_round_if_due(self, now: datetime.datetime) -> _Round:
        if self._latest is None or not self._latest.fresh_at(now):
            self._latest = await self._refresh(now)
        return self._latest

    async def _refresh(self, now: datetime.datetime) -> _Round:
        rail_key = self._settings.rail.api_key.get_secret_value()
        tfl_key = self._settings.tfl.app_key.get_secret_value()
        boards, stops = self._settings.boards, self._settings.bus_stops
        unnamed = [i for i, known in enumerate(self._identities) if known.stop is None]
        board_results, stop_results, lookups = await asyncio.gather(
            asyncio.gather(*(fetch_board(self._client, rail_key, b) for b in boards)),
            asyncio.gather(*(fetch_stop(self._client, tfl_key, s) for s in stops)),
            asyncio.gather(
                *(fetch_identity(self._client, tfl_key, stops[i]) for i in unnamed)
            ),
        )
        self._learn_identities(unnamed, lookups, stop_results)
        for successes, results in (
            (self._board_success, board_results),
            (self._stop_success, stop_results),
        ):
            for index, result in enumerate(results):
                if result is not None:
                    successes[index] = now
        self._keep_evidence(board_results)
        return _Round(now, list(board_results), list(stop_results))

    def _keep_evidence(self, answers: Sequence[BoardAnswer | None]) -> None:
        """A failed board says nothing, and an Overground train once shown stands."""
        for index, answer in enumerate(answers):
            evidence = self._evidence[index]
            if answer and (
                answer.has_overground or not (evidence and evidence.has_overground)
            ):
                self._evidence[index] = answer

    def _learn_identities(
        self,
        unnamed: list[int],
        lookups: Sequence[StopIdentity | None],
        stop_results: Sequence[list[Prediction] | None],
    ) -> None:
        """A lookup fills a stop's gaps first; its predictions, being fresher, win
        over it."""
        for index, found in zip(unnamed, lookups):
            if found is not None:
                self._identities[index] = self._identities[index].filled_from(found)
        for index, (stop, result) in enumerate(
            zip(self._settings.bus_stops, stop_results)
        ):
            if result is not None:
                self._identities[index] = self._identities[index].seen(stop, result)

    def _counted_station(self, index: int) -> Station | None:
        """A board's station, if known and its card is empty or has ever shown a
        London Overground train."""
        evidence = self._evidence[index]
        if evidence and (evidence.has_overground or evidence.is_empty):
            return self._stations[index]
        return None

    def _render_rail(
        self, now: datetime.datetime, latest: _Round
    ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        """The boards' entries and their disruptions."""
        rail: list[dict[str, Any]] = []
        disruptions: list[dict[str, str]] = []
        for index, (board, answer, fetched_at) in enumerate(
            zip(self._settings.boards, latest.boards, self._board_success)
        ):
            entry = render_board(
                board, answer.directions if answer else None, fetched_at
            )
            line_status, disruption = self._board_status(
                board.crs, self._counted_station(index), now
            )
            if listed := _at_station(board.name, disruption):
                disruptions.append(listed)
            rail.append({**entry, "line_status": line_status})
        return rail, disruptions

    def _board_status(
        self, crs: str, station: Station | None, now: datetime.datetime
    ) -> tuple[str | None, dict[str, str] | None]:
        """A rail card's line status and next disruption, from TfL where station is
        on its network and from National Rail."""
        tfl_status, tfl_disruption = (
            card_status(self._statuses, station, now) if station else (None, None)
        )
        status, here, further = self._national_rail.station_news(crs, now)
        # Whatever is at the station comes before anything further along. Of two that
        # start on one day, the one listed is from whichever gave the title.
        nearest = (tfl_disruption, here) if tfl_status else (here, tfl_disruption)
        earliest = min(
            filter(None, nearest),
            key=lambda d: d["from"],
            default=further,
        )
        return tfl_status or status, earliest

    def _render_stops(
        self, now: datetime.datetime, latest: _Round, asleep: bool
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, str]]]:
        """The bus stops' entries, the tram stops' and the latter's disruptions."""
        buses: list[dict[str, Any]] = []
        trams: list[dict[str, Any]] = []
        disruptions: list[dict[str, str]] = []
        for stop, data, fetched_at, identity in zip(
            self._settings.bus_stops,
            latest.stops,
            self._stop_success,
            self._identities,
        ):
            entry = render_stop(stop, data, identity, fetched_at, now, asleep)
            if stop.is_tram:
                line_status, disruption = card_status(
                    self._statuses, Station.tram_stop(stop.naptan_id), now
                )
                if listed := _at_station(entry["stop"] or "Tram stop", disruption):
                    disruptions.append(listed)
                trams.append({**entry, "line_status": line_status})
            else:
                buses.append(entry)
        return buses, trams, disruptions

    def _render(
        self, now: datetime.datetime, latest: _Round, asleep: bool
    ) -> dict[str, Any]:
        rail, rail_disruptions = self._render_rail(now, latest)
        buses, trams, tram_disruptions = self._render_stops(now, latest, asleep)
        return {
            "generated_at": now.isoformat(),
            "asleep": asleep,
            "rail": rail,
            "buses": buses,
            "trams": trams,
            "disruptions": rail_disruptions + tram_disruptions,
            "weather": render_weather(
                self._forecast,
                self._forecast_success,
                self._forecast_stale,
                now,
                self._air,
            ),
            "calendar": None,
            "bins": self._bin_reminder.next_collection(now.date()),
        }


def make_server(feed: Feed, host: str, port: int) -> ThreadingHTTPServer:
    """An HTTP server, not yet serving, that delegates every GET to feed."""

    class Handler(BaseHTTPRequestHandler):
        """Delegates every GET to the feed."""

        def do_GET(self) -> None:  # pylint: disable=invalid-name
            """Answer a GET from the feed."""
            response = feed.get(self.path)
            try:
                self.send_response(response.status)
                self.send_header("Content-Type", response.content_type)
                self.send_header("Content-Length", str(len(response.body)))
                for name, value in response.headers.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(response.body)
            except BrokenPipeError, ConnectionResetError:
                logger.debug("Client left before the answer to %s", self.path)

        def log_message(
            self, format: str, *args: Any
        ) -> None:  # pylint: disable=redefined-builtin
            """Send the access log through logging."""
            logger.info(format, *args)

    return ThreadingHTTPServer((host, port), Handler)


def serve(feed: Feed, port: int) -> None:
    """Serve feed over HTTP until interrupted."""
    with make_server(feed, "", port) as server:
        server.serve_forever()
