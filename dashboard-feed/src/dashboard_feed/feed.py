"""Builds dashboard.json and serves it over HTTP."""

import asyncio
import json
import logging
import threading
from collections.abc import Coroutine
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import TracebackType
from typing import Any, Self

import httpx

from dashboard_feed.clock import Clock, LocalClock
from dashboard_feed.config import Settings
from dashboard_feed.rail import fetch_board
from dashboard_feed.tfl import TRAM_PREFIX, fetch_stop

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Response:
    """What the feed answers a GET with."""

    status: int
    body: bytes
    content_type: str


class Feed:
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
        if path != "/dashboard.json":
            return Response(404, b"not found", "text/plain")
        body = json.dumps(self._run(self._dashboard())).encode()
        return Response(200, body, "application/json")

    async def _dashboard(self) -> dict[str, Any]:
        rail_key = self._settings.rail.api_key.get_secret_value()
        tfl_key = self._settings.tfl.app_key.get_secret_value()
        rail, *stops = await asyncio.gather(
            asyncio.gather(
                *(
                    fetch_board(self._client, rail_key, board, self._clock)
                    for board in self._settings.boards
                )
            ),
            *(
                fetch_stop(self._client, tfl_key, stop, self._clock)
                for stop in self._settings.bus_stops
            ),
        )
        buses: list[dict[str, Any]] = []
        trams: list[dict[str, Any]] = []
        for stop, entries in zip(self._settings.bus_stops, stops):
            is_tram = stop.naptan_id.startswith(TRAM_PREFIX)
            (trams if is_tram else buses).extend(entries)
        return {
            "generated_at": self._clock.now().isoformat(),
            "asleep": False,
            "rail": list(rail),
            "buses": buses,
            "trams": trams,
            "weather": None,
            "calendar": None,
        }


def make_server(feed: Feed, host: str, port: int) -> ThreadingHTTPServer:
    """An HTTP server, not yet serving, that delegates every GET to feed."""

    class Handler(BaseHTTPRequestHandler):
        """Delegates every GET to the feed."""

        def do_GET(self) -> None:  # pylint: disable=invalid-name
            """Answer a GET from the feed."""
            response = feed.get(self.path)
            self.send_response(response.status)
            self.send_header("Content-Type", response.content_type)
            self.send_header("Content-Length", str(len(response.body)))
            self.end_headers()
            self.wfile.write(response.body)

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
