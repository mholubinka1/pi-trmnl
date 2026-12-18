import asyncio
import datetime
import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import jsonschema
import pytest

from dashboard_feed import rail
from dashboard_feed.config import Settings
from dashboard_feed.feed import Feed, make_server

RAIL_FIXTURES = Path(__file__).parent / "fixtures" / "rail"
SCHEMA = json.loads(
    (Path(__file__).parents[1] / "schema" / "dashboard.schema.json").read_text()
)
LONDON = ZoneInfo("Europe/London")
STATIONS = {
    "PHJ": "Placeholder Junction",
    "QXA": "Quayside Abbey",
    "RVL": "Riverside Low",
    "WDM": "Woodmere",
}
RAIL_KEY = "test-rail-key"

RailReply = Callable[[httpx.Request], httpx.Response]


class FixedClock:
    """A clock stopped at one moment."""

    def __init__(self, moment: datetime.datetime) -> None:
        self.moment = moment

    def now(self) -> datetime.datetime:
        return self.moment


def settings_for(*stations: str) -> Settings:
    return Settings.model_validate(config_for(*stations))


def config_for(*stations: str) -> dict[str, Any]:
    return {
        "tfl": {"app_key": "test-tfl-key"},
        "rail": {"api_key": RAIL_KEY},
        "schedule": {
            "sleep_start": "00:30",
            "sleep_end": "06:30",
            "refresh_seconds": 60,
        },
        "boards": [
            {
                "name": STATIONS[crs],
                "crs": crs,
                "directions": [
                    {"label": "Northbound", "destinations": ["NTH"]},
                    {"label": "Southbound", "destinations": ["STH", "SBY"]},
                ],
            }
            for crs in stations
        ],
        "bus_stops": [],
        "weather": {"postcode": "ZZ1 1ZZ", "days": 7},
    }


def recorded(fixture: str) -> RailReply:
    """Serve one recorded board: synthetic, in the LDBWS GetDepBoardWithDetails shape."""

    def reply(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=(RAIL_FIXTURES / fixture).read_bytes())

    return reply


def rail_transport(replies: dict[str, RailReply]) -> httpx.MockTransport:
    """Answer each station's board call from replies, keyed by CRS. A call that
    doesn't ask for RDM's maximum of 25 rows is refused, so every rail scenario
    pins it: the real default of 10 can leave a busy station's direction empty."""

    def handler(request: httpx.Request) -> httpx.Response:
        *_, operation, crs = request.url.path.split("/")
        if (
            request.url.host != "api1.raildata.org.uk"
            or operation != "GetDepBoardWithDetails"
            or request.url.params.get("numRows") != "25"
            or request.headers.get("x-apikey") != RAIL_KEY
            or crs not in replies
        ):
            return httpx.Response(404)
        return replies[crs](request)

    return httpx.MockTransport(handler)


def dashboard(
    replies: dict[str, RailReply],
    stations: tuple[str, ...] | None = None,
    moment: datetime.datetime = datetime.datetime(2026, 12, 14, 8, 0, tzinfo=LONDON),
) -> dict[str, Any]:
    """GET /dashboard.json from a feed whose rail calls are answered by replies."""
    settings = settings_for(*(stations or tuple(replies)))
    with Feed(settings, FixedClock(moment), rail_transport(replies)) as feed:
        response = feed.get("/dashboard.json")
    assert response.status == 200
    document: dict[str, Any] = json.loads(response.body)
    jsonschema.validate(document, SCHEMA)
    return document


def departures(board: dict[str, Any], label: str) -> list[dict[str, Any]]:
    (direction,) = [d for d in board["directions"] if d["label"] == label]
    return list(direction["departures"])


def test_each_station_appears_split_into_its_two_directions() -> None:
    # Given recorded boards for four stations
    replies = {crs: recorded(f"board-{crs}.json") for crs in STATIONS}

    # When Terminus GETs /dashboard.json
    document = dashboard(replies)

    # Then each station appears with two directions, each departure in full
    assert [board["station"] for board in document["rail"]] == list(STATIONS.values())
    for board in document["rail"]:
        assert board["status"] == "available"
        assert departures(board, "Northbound") == [
            {
                "scheduled": "08:04",
                "expected": None,
                "platform": "1",
                "destinations": ["Northgate Central"],
                "status": "on_time",
            }
        ]
        assert departures(board, "Southbound") == [
            {
                "scheduled": "08:07",
                "expected": None,
                "platform": "2",
                "destinations": ["Southport Lane"],
                "status": "on_time",
            }
        ]


def test_each_departure_reports_its_running_status() -> None:
    # Given a board with on-time, late, delayed, cancelled and no-report services
    replies = {"PHJ": recorded("board-statuses.json")}

    # When the JSON is built
    (board,) = dashboard(replies)["rail"]

    # Then each status is reported correctly
    assert [
        (d["scheduled"], d["status"], d["expected"])
        for d in departures(board, "Northbound")
    ] == [
        ("08:10", "on_time", None),
        ("08:12", "late", "08:19"),
        ("08:14", "delayed", None),
        ("08:16", "cancelled", None),
        ("08:18", "no_report", None),
    ]


def test_a_dividing_train_shows_both_portions_destinations_on_one_departure() -> None:
    # Given a split train
    replies = {"PHJ": recorded("board-split.json")}

    # When the JSON is built
    (board,) = dashboard(replies)["rail"]

    # Then both portions' destinations are shown on the one departure
    (departure,) = departures(board, "Northbound")
    assert departure["destinations"] == ["Northgate Central", "Westerton"]


def test_a_station_with_no_departures_keeps_both_directions_empty() -> None:
    # Given a station with no departures
    replies = {"PHJ": recorded("board-empty.json")}

    # When the JSON is built
    (board,) = dashboard(replies)["rail"]

    # Then its directions are present and empty, not missing
    assert board["status"] == "available"
    assert board["directions"] == [
        {"label": "Northbound", "departures": []},
        {"label": "Southbound", "departures": []},
    ]


def test_a_departure_going_neither_configured_way_is_left_off() -> None:
    # Given a board with one train calling only elsewhere and one calling at SBY
    replies = {"PHJ": recorded("board-elsewhere.json")}

    # When the JSON is built
    (board,) = dashboard(replies)["rail"]

    # Then only the SBY train shows, under the direction listing SBY
    assert departures(board, "Northbound") == []
    assert [d["scheduled"] for d in departures(board, "Southbound")] == ["08:24"]


def test_a_station_configured_twice_splits_by_each_boards_own_directions() -> None:
    # Given one station configured twice, its directions labelled differently
    config = config_for("PHJ")
    config["boards"].append(
        {
            "name": "Placeholder Junction",
            "crs": "PHJ",
            "directions": [
                {"label": "Up", "destinations": ["STH", "SBY"]},
                {"label": "Down", "destinations": ["NTH"]},
            ],
        }
    )
    settings = Settings.model_validate(config)
    replies = {"PHJ": recorded("board-PHJ.json")}
    moment = datetime.datetime(2026, 12, 14, 8, 0, tzinfo=LONDON)

    # When Terminus GETs /dashboard.json
    with Feed(settings, FixedClock(moment), rail_transport(replies)) as feed:
        document = json.loads(feed.get("/dashboard.json").body)

    # Then each board shows its own directions
    labels = [[d["label"] for d in board["directions"]] for board in document["rail"]]
    assert labels == [["Northbound", "Southbound"], ["Up", "Down"]]
    assert [d["scheduled"] for d in departures(document["rail"][1], "Up")] == ["08:07"]


def times_out(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("no answer", request=request)


def answers(status: int, content: bytes = b"") -> RailReply:
    return lambda _: httpx.Response(status, content=content)


def a_board_whose_first_service_has(**fields: object) -> RailReply:
    """QXA's recorded board with fields of its first (northbound) service replaced."""
    board = json.loads((RAIL_FIXTURES / "board-QXA.json").read_text())
    board["trainServices"][0].update(fields)
    return answers(200, json.dumps(board).encode())


@pytest.mark.parametrize(
    ("reply", "status"),
    [(recorded("board-PHJ.json"), "available"), (answers(503), "unavailable")],
    ids=["available", "unavailable"],
)
def test_a_station_with_one_direction_shows_only_that_direction(
    reply: RailReply, status: str
) -> None:
    # Given a station configured with only its northbound direction
    config = config_for("PHJ")
    config["boards"][0]["directions"] = [
        {"label": "Northbound", "destinations": ["NTH"]}
    ]
    settings = Settings.model_validate(config)
    moment = datetime.datetime(2026, 12, 14, 8, 0, tzinfo=LONDON)

    # When Terminus GETs /dashboard.json
    with Feed(settings, FixedClock(moment), rail_transport({"PHJ": reply})) as feed:
        document = json.loads(feed.get("/dashboard.json").body)

    # Then the board has just that direction, and the document meets the schema
    jsonschema.validate(document, SCHEMA)
    (board,) = document["rail"]
    assert board["status"] == status
    assert [d["label"] for d in board["directions"]] == ["Northbound"]


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(times_out, id="timeout"),
        pytest.param(answers(429), id="429"),
        pytest.param(answers(503), id="5xx"),
        pytest.param(answers(200, b"<html>not json"), id="bad JSON"),
        pytest.param(answers(200, b"[]"), id="wrong shape"),
        pytest.param(answers(200, b"[" * 100_000), id="too deeply nested"),
        pytest.param(answers(200, b'{"trainServices": {}}'), id="services not a list"),
        pytest.param(a_board_whose_first_service_has(std=None), id="no scheduled time"),
        pytest.param(
            a_board_whose_first_service_has(std="8:04"), id="malformed scheduled time"
        ),
        pytest.param(
            a_board_whose_first_service_has(destination=[{"locationName": None}]),
            id="unnamed destination",
        ),
        pytest.param(
            a_board_whose_first_service_has(platform=7), id="numeric platform"
        ),
        pytest.param(
            a_board_whose_first_service_has(destination=[]), id="no destination"
        ),
    ],
)
def test_one_failing_station_leaves_the_other_boards_intact(
    failure: RailReply,
) -> None:
    # Given one station's call fails
    replies = {crs: recorded(f"board-{crs}.json") for crs in STATIONS}
    replies["QXA"] = failure

    # When the JSON is built
    document = dashboard(replies)

    # Then only that board is unavailable and the others are intact
    boards = {board["crs"]: board for board in document["rail"]}
    assert boards.pop("QXA")["status"] == "unavailable"
    for board in boards.values():
        assert board["status"] == "available"
        assert [d["scheduled"] for d in departures(board, "Northbound")] == ["08:04"]


def test_a_board_that_never_finishes_replying_is_unavailable_and_the_rest_intact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given one station's reply that never completes, and a short board deadline
    monkeypatch.setattr(rail, "BOARD_DEADLINE_SECONDS", 1)
    replies = {crs: recorded(f"board-{crs}.json") for crs in STATIONS}

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/QXA"):
            await asyncio.sleep(3600)
        return replies[request.url.path.rsplit("/", 1)[1]](request)

    settings = settings_for(*STATIONS)
    moment = datetime.datetime(2026, 12, 14, 8, 0, tzinfo=LONDON)

    # When the JSON is built
    with Feed(settings, FixedClock(moment), httpx.MockTransport(handler)) as feed:
        response = feed.get("/dashboard.json")

    # Then only that board is unavailable and the others are intact
    boards = {board["crs"]: board for board in json.loads(response.body)["rail"]}
    assert boards.pop("QXA")["status"] == "unavailable"
    for board in boards.values():
        assert board["status"] == "available"


def test_every_response_is_timestamped_in_london_time() -> None:
    # Given a summer moment, read from a clock that keeps UTC
    summer_morning = datetime.datetime(2026, 7, 1, 7, 0, tzinfo=datetime.UTC)
    replies = {crs: recorded(f"board-{crs}.json") for crs in STATIONS}

    # When I read the response
    document = dashboard(replies, moment=summer_morning)

    # Then it has generated_at and each board has fetched_at in Europe/London
    assert document["generated_at"] == "2026-07-01T08:00:00+01:00"
    assert {board["fetched_at"] for board in document["rail"]} == {
        "2026-07-01T08:00:00+01:00"
    }


def test_the_running_server_reports_health_and_refuses_other_paths() -> None:
    # Given the server is running with config loaded
    with (
        Feed(
            settings_for("PHJ"), FixedClock(datetime.datetime.now(datetime.UTC))
        ) as feed,
        make_server(feed, "127.0.0.1", 0) as server,
    ):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            # When I GET /health, and then some other path
            health = httpx.get(f"{base}/health")
            other = httpx.get(f"{base}/admin")
        finally:
            server.shutdown()

    # Then /health returns 200 OK and the other path 404
    assert (health.status_code, health.text) == (200, "OK")
    assert other.status_code == 404
