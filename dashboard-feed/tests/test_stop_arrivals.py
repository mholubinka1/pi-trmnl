import asyncio
import datetime
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import jsonschema
import pytest

from dashboard_feed import tfl
from dashboard_feed.config import Settings
from dashboard_feed.feed import Feed

FIXTURES = Path(__file__).parent / "fixtures"
SCHEMA = json.loads(
    (Path(__file__).parents[1] / "schema" / "dashboard.schema.json").read_text()
)
LONDON = ZoneInfo("Europe/London")
EIGHT_AM = datetime.datetime(2026, 12, 14, 8, 0, tzinfo=LONDON)
TFL_KEY = "test-tfl-key"
RAIL_KEY = "test-rail-key"
TRAM_STOP = "940GZZPLHALT"
BUS_STOPS = [
    "490000000001A",
    "490000000002B",
    "490000000003C",
    "490000000004D",
    "490000000005E",
]

Reply = Callable[[httpx.Request], httpx.Response]


class FixedClock:
    """A clock stopped at one moment."""

    def __init__(self, moment: datetime.datetime) -> None:
        self.moment = moment

    def now(self) -> datetime.datetime:
        return self.moment


def settings_for(stops: list[str], stations: list[str]) -> Settings:
    return Settings.model_validate(
        {
            "tfl": {"app_key": TFL_KEY},
            "rail": {"api_key": RAIL_KEY},
            "schedule": {
                "sleep_start": "00:30",
                "sleep_end": "06:30",
                "refresh_seconds": 60,
            },
            "boards": [
                {
                    "name": f"Station {crs}",
                    "crs": crs,
                    "directions": [
                        {"label": "Northbound", "destinations": ["NTH"]},
                        {"label": "Southbound", "destinations": ["STH", "SBY"]},
                    ],
                }
                for crs in stations
            ],
            "bus_stops": [{"naptan_id": stop} for stop in stops],
            "weather": {"latitude": 51.5, "longitude": -0.12, "days": 7},
        }
    )


def recorded(path: str) -> Reply:
    """Serve one synthetic recorded reply: TfL Prediction or LDBWS board shape."""

    def reply(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=(FIXTURES / path).read_bytes())

    return reply


def transport(stops: dict[str, Reply], boards: dict[str, Reply]) -> httpx.MockTransport:
    """Answer each stop's Arrivals call from stops, keyed by NaPTAN id, and each
    station's board from boards, keyed by CRS. A call without its key in a header is
    refused, and so is a TfL key in the URL, where the access log would record it."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.host == "api.tfl.gov.uk":
            _, kind, stop, operation = url.path.split("/")
            if (
                kind == "StopPoint"
                and operation == "Arrivals"
                and request.headers.get("app_key") == TFL_KEY
                and "app_key" not in url.params
                and stop in stops
            ):
                return stops[stop](request)
        if url.host == "api1.raildata.org.uk":
            crs = url.path.rsplit("/", 1)[1]
            if request.headers.get("x-apikey") == RAIL_KEY and crs in boards:
                return boards[crs](request)
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def dashboard(
    stops: dict[str, Reply],
    boards: dict[str, Reply] | None = None,
    moment: datetime.datetime = EIGHT_AM,
) -> dict[str, Any]:
    """GET /dashboard.json from a feed whose upstream calls are answered by replies."""
    boards = boards or {}
    settings = settings_for(list(stops), list(boards))
    with Feed(settings, FixedClock(moment), transport(stops, boards)) as feed:
        response = feed.get("/dashboard.json")
    assert response.status == 200
    document: dict[str, Any] = json.loads(response.body)
    jsonschema.validate(document, SCHEMA)
    return document


def recorded_stops() -> dict[str, Reply]:
    return {
        stop: recorded(f"tfl/arrivals-{stop}.json") for stop in [TRAM_STOP, *BUS_STOPS]
    }


def arrival(route: str, destination: str, minutes: int) -> dict[str, Any]:
    return {
        "route": route,
        "destination": destination,
        "minutes": minutes,
        "time": f"{minutes} min",
    }


def test_each_stop_shows_its_next_arrivals_in_config_order() -> None:
    # Given recorded arrivals for 5 bus stops and the tram stop
    stops = recorded_stops()

    # When Terminus GETs /dashboard.json
    document = dashboard(stops)

    # Then each stop shows its next arrivals, soonest first, in config order
    fetched_at = "2026-12-14T08:00:00+00:00"
    assert document["buses"] == [
        {
            "naptan_id": "490000000001A",
            "stop": "Placeholder Road",
            "letter": "P",
            "towards": "Northgate",
            "status": "available",
            "fetched_at": fetched_at,
            "arrivals": [
                arrival("902", "Northgate Park", 2),
                arrival("901", "Northgate Central", 7),
            ],
        },
        {
            "naptan_id": "490000000002B",
            "stop": "Quayside Abbey",
            "letter": "Q",
            "towards": "Southport",
            "status": "available",
            "fetched_at": fetched_at,
            "arrivals": [arrival("903", "Southport Lane", 12)],
        },
        {
            "naptan_id": "490000000003C",
            "stop": "Riverside Low",
            "letter": "R",
            "towards": "Westerton",
            "status": "available",
            "fetched_at": fetched_at,
            "arrivals": [arrival("901", "Westerton", 4)],
        },
        {
            "naptan_id": "490000000004D",
            "stop": "Woodmere Green",
            "letter": "S",
            "towards": "Eastbury",
            "status": "available",
            "fetched_at": fetched_at,
            "arrivals": [arrival("904", "Eastbury", 20)],
        },
        {
            "naptan_id": "490000000005E",
            "stop": "Elm Parade",
            "letter": "T",
            "towards": "Northgate",
            "status": "available",
            "fetched_at": fetched_at,
            "arrivals": [arrival("905", "Northgate Central", 9)],
        },
    ]
    assert document["trams"] == [
        {
            "naptan_id": TRAM_STOP,
            "stop": "Placeholder Halt",
            "direction": "outbound",
            "towards": "Westerton",
            "status": "available",
            "fetched_at": fetched_at,
            "arrivals": [
                arrival("Tram", "Westerton", 3),
                arrival("Tram", "Westerton", 15),
            ],
        },
        {
            "naptan_id": TRAM_STOP,
            "stop": "Placeholder Halt",
            "direction": "inbound",
            "towards": "Eastbury",
            "status": "available",
            "fetched_at": fetched_at,
            "arrivals": [arrival("Tram", "Eastbury", 6)],
        },
    ]


def replying_with_one_arrival_at(expected: str) -> Reply:
    """The first bus stop's recorded reply, cut to one arrival expected at a time."""
    first, *_ = json.loads((FIXTURES / "tfl/arrivals-490000000001A.json").read_text())
    first["expectedArrival"] = f"2026-12-14T{expected}Z"
    return lambda _: httpx.Response(200, content=json.dumps([first]).encode())


@pytest.mark.parametrize(
    ("expected", "minutes", "time"),
    [
        pytest.param("08:00:45", 0, "Due", id="45 s away"),
        pytest.param("07:59:50", 0, "Due", id="just passed"),
        pytest.param("08:01:00", 1, "1 min", id="a minute away"),
    ],
)
def test_an_arrival_under_a_minute_away_is_due(
    expected: str, minutes: int, time: str
) -> None:
    # Given an arrival under 60 s away (or exactly a minute, for contrast)
    stops = {"490000000001A": replying_with_one_arrival_at(expected)}

    # When the JSON is built
    (stop,) = dashboard(stops)["buses"]

    # Then its time is "Due"
    assert [(a["minutes"], a["time"]) for a in stop["arrivals"]] == [(minutes, time)]


def times_out(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("no answer", request=request)


def answers(status: int, content: bytes = b"") -> Reply:
    return lambda _: httpx.Response(status, content=content)


def a_reply_whose_first_arrival_has(**fields: object) -> Reply:
    """The second bus stop's recorded reply with fields of its arrival replaced."""
    arrivals = json.loads((FIXTURES / "tfl/arrivals-490000000002B.json").read_text())
    arrivals[0].update(fields)
    return answers(200, json.dumps(arrivals).encode())


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(times_out, id="timeout"),
        pytest.param(answers(429), id="429"),
        pytest.param(answers(503), id="5xx"),
        pytest.param(answers(200, b"<html>not json"), id="bad JSON"),
        pytest.param(answers(200, b"{}"), id="wrong shape"),
        pytest.param(answers(200, b'["not an arrival"]'), id="arrival not an object"),
        pytest.param(
            a_reply_whose_first_arrival_has(expectedArrival=None),
            id="no expected time",
        ),
        pytest.param(
            a_reply_whose_first_arrival_has(expectedArrival="soon"),
            id="malformed expected time",
        ),
        pytest.param(
            a_reply_whose_first_arrival_has(expectedArrival="2026-12-14T08:05:00"),
            id="expected time without a zone",
        ),
        pytest.param(a_reply_whose_first_arrival_has(lineName=None), id="no route"),
        pytest.param(
            a_reply_whose_first_arrival_has(destinationName=42),
            id="numeric destination",
        ),
        pytest.param(
            a_reply_whose_first_arrival_has(stationName=None), id="unnamed stop"
        ),
    ],
)
def test_one_failing_stop_leaves_rail_and_the_other_stops_intact(
    failure: Reply,
) -> None:
    # Given one stop's call fails
    stops = recorded_stops()
    stops["490000000002B"] = failure
    boards = {"PHJ": recorded("rail/board-PHJ.json")}

    # When the JSON is built
    document = dashboard(stops, boards)

    # Then only that stop is unavailable, and rail and the other stops are intact
    buses = {stop["naptan_id"]: stop for stop in document["buses"]}
    assert buses.pop("490000000002B") == {
        "naptan_id": "490000000002B",
        "stop": None,
        "letter": None,
        "towards": None,
        "status": "unavailable",
        "fetched_at": None,
        "arrivals": [],
    }
    assert all(stop["status"] == "available" for stop in buses.values())
    assert all(stop["arrivals"] for stop in buses.values())
    assert [tram["status"] for tram in document["trams"]] == ["available"] * 2
    assert [board["status"] for board in document["rail"]] == ["available"]


def a_tram_reply_whose_first_arrival_heads(direction: str) -> Reply:
    """The tram stop's recorded reply with its first arrival's direction replaced."""
    arrivals = json.loads((FIXTURES / f"tfl/arrivals-{TRAM_STOP}.json").read_text())
    arrivals[0]["direction"] = direction
    return answers(200, json.dumps(arrivals).encode())


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(answers(503), id="5xx"),
        pytest.param(
            a_tram_reply_whose_first_arrival_heads("sideways"), id="unknown direction"
        ),
    ],
)
def test_a_failing_tram_stop_marks_both_its_directions_unavailable(
    failure: Reply,
) -> None:
    # Given the tram stop's call fails
    stops = recorded_stops()
    stops[TRAM_STOP] = failure

    # When the JSON is built
    document = dashboard(stops)

    # Then both its directions are unavailable and empty, and the buses intact
    assert [
        (t["direction"], t["status"], t["towards"], t["arrivals"])
        for t in document["trams"]
    ] == [("outbound", "unavailable", None, []), ("inbound", "unavailable", None, [])]
    assert all(stop["status"] == "available" for stop in document["buses"])


def test_a_stop_that_never_finishes_replying_is_unavailable_and_the_rest_intact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given one stop's reply that never completes, and a short stop deadline
    monkeypatch.setattr(tfl, "STOP_DEADLINE_SECONDS", 1)
    stops = recorded_stops()

    async def never(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(3600)
        raise AssertionError("unreachable")

    stops["490000000002B"] = never  # type: ignore[assignment]

    # When the JSON is built
    document = dashboard(stops)

    # Then only that stop is unavailable
    assert [stop["status"] for stop in document["buses"]] == [
        "available",
        "unavailable",
        "available",
        "available",
        "available",
    ]


def test_the_tfl_key_never_reaches_the_logs(caplog: pytest.LogCaptureFixture) -> None:
    # Given recorded arrivals, and every logger recording at INFO
    caplog.set_level(logging.INFO)

    # When Terminus GETs /dashboard.json
    dashboard(recorded_stops())

    # Then every stop's call was logged, and none of them with the TfL key
    assert caplog.text.count("api.tfl.gov.uk") == 6
    assert TFL_KEY not in caplog.text
