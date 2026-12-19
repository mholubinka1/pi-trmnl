import asyncio
import contextlib
import datetime
import json
import logging
from collections.abc import Callable, Iterator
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

    def advance(self, seconds: float) -> None:
        """Move the clock on, as between two refreshes."""
        self.moment += datetime.timedelta(seconds=seconds)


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
            "weather": {"postcode": "ZZ1 1ZZ", "days": 7},
        }
    )


def recorded(path: str) -> Reply:
    """Serve one synthetic recorded reply: TfL Prediction or LDBWS board shape."""

    def reply(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=(FIXTURES / path).read_bytes())

    return reply


def transport(
    stops: dict[str, Reply],
    boards: dict[str, Reply],
    stoppoints: dict[str, Reply] | None = None,
) -> httpx.MockTransport:
    """Answer each stop's Arrivals call from stops and its StopPoint lookup from
    stoppoints, both keyed by NaPTAN id, and each station's board from boards, keyed
    by CRS. The dicts are read per call, so a test may change a reply between
    refreshes. A call without its key in a header is refused, and so is a TfL key in
    the URL, where the access log would record it."""
    stoppoints = {} if stoppoints is None else stoppoints

    def handler(request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.host == "api.tfl.gov.uk":
            kind, stop, *operation = url.path.strip("/").split("/")
            replies = stops if operation == ["Arrivals"] else stoppoints
            if (
                kind == "StopPoint"
                and operation in (["Arrivals"], [])
                and request.headers.get("app_key") == TFL_KEY
                and "app_key" not in url.params
                and stop in replies
            ):
                return replies[stop](request)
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

    # Then every stop's Arrivals call and StopPoint lookup was logged, and none of
    # them with the TfL key
    assert caplog.text.count("api.tfl.gov.uk") == 12
    assert TFL_KEY not in caplog.text


PAST_THE_CACHE = 61  # seconds: the next GET starts a new refresh


@contextlib.contextmanager
def running_feed(
    stops: dict[str, Reply],
    stoppoints: dict[str, Reply] | None = None,
    clock: FixedClock | None = None,
) -> Iterator[Callable[[], dict[str, Any]]]:
    """A running feed, and a function that GETs /dashboard.json from it. Replies
    are read per call, so a test may change them between GETs."""
    clock = clock or FixedClock(EIGHT_AM)
    settings = settings_for(list(stops), [])
    with Feed(settings, clock, transport(stops, {}, stoppoints)) as feed:

        def get() -> dict[str, Any]:
            response = feed.get("/dashboard.json")
            assert response.status == 200
            document: dict[str, Any] = json.loads(response.body)
            jsonschema.validate(document, SCHEMA)
            return document

        yield get


def identity(entry: dict[str, Any]) -> tuple[Any, ...]:
    """A bus entry's stop, letter and towards."""
    return (entry["stop"], entry["letter"], entry["towards"])


def test_a_bus_stop_with_nothing_due_now_keeps_its_last_known_identity() -> None:
    # Given a bus stop that had arrivals at the last refresh
    stops = {"490000000001A": recorded("tfl/arrivals-490000000001A.json")}
    clock = FixedClock(EIGHT_AM)
    with running_feed(stops, clock=clock) as get:
        get()

        # and has none now
        stops["490000000001A"] = answers(200, b"[]")
        clock.advance(PAST_THE_CACHE)

        # When the feed refreshes
        (stop,) = get()["buses"]

    # Then its stop, letter and towards keep their last known values
    assert identity(stop) == ("Placeholder Road", "P", "Northgate")
    assert (stop["status"], stop["arrivals"]) == ("available", [])


def test_a_failing_bus_stop_keeps_its_last_known_identity() -> None:
    # Given a bus stop that had arrivals
    stops = {"490000000001A": recorded("tfl/arrivals-490000000001A.json")}
    clock = FixedClock(EIGHT_AM)
    with running_feed(stops, clock=clock) as get:
        get()

        # and whose Arrivals call now fails
        stops["490000000001A"] = answers(503)
        clock.advance(PAST_THE_CACHE)

        # When the feed refreshes
        (stop,) = get()["buses"]

    # Then it is unavailable and keeps its stop, letter and towards
    assert identity(stop) == ("Placeholder Road", "P", "Northgate")
    assert (stop["status"], stop["arrivals"]) == ("unavailable", [])


def test_a_bus_stop_with_nothing_due_since_start_up_is_named_by_its_lookup() -> None:
    # Given a bus stop that has never had arrivals since start-up
    stops = {"490000000004D": answers(200, b"[]")}
    stoppoints = {"490000000004D": recorded("tfl/stoppoint-490000000004D.json")}

    # When the feed refreshes
    with running_feed(stops, stoppoints) as get:
        (stop,) = get()["buses"]

    # Then its stop, letter and towards come from its StopPoint lookup
    assert identity(stop) == ("Woodmere Green", "S", "Eastbury")
    assert (stop["status"], stop["arrivals"]) == ("available", [])


def test_a_tram_stop_with_nothing_due_keeps_its_name_and_each_directions_towards() -> (
    None
):
    # Given a tram stop that had arrivals both ways
    stops = {TRAM_STOP: recorded(f"tfl/arrivals-{TRAM_STOP}.json")}
    clock = FixedClock(EIGHT_AM)
    with running_feed(stops, clock=clock) as get:
        get()

        # and now has none
        stops[TRAM_STOP] = answers(200, b"[]")
        clock.advance(PAST_THE_CACHE)

        # When the feed refreshes
        trams = get()["trams"]

    # Then both directions keep the stop name and their own towards
    assert [
        (t["direction"], t["stop"], t["towards"], t["arrivals"]) for t in trams
    ] == [
        ("outbound", "Placeholder Halt", "Westerton", []),
        ("inbound", "Placeholder Halt", "Eastbury", []),
    ]


def test_a_tram_stop_never_seen_with_arrivals_is_named_by_its_lookup() -> None:
    # Given a tram stop that has never had arrivals
    stops = {TRAM_STOP: answers(200, b"[]")}
    stoppoints = {TRAM_STOP: recorded(f"tfl/stoppoint-{TRAM_STOP}.json")}

    # When the feed refreshes
    with running_feed(stops, stoppoints) as get:
        trams = get()["trams"]

    # Then both directions carry the looked-up stop name and no towards
    assert [(t["direction"], t["stop"], t["towards"]) for t in trams] == [
        ("outbound", "Placeholder Halt", None),
        ("inbound", "Placeholder Halt", None),
    ]


def a_stoppoint_reply_naming_the_stop(name: str) -> Reply:
    """The recorded StopPoint lookup for 490000000004D, with every node renamed."""
    tree = json.loads((FIXTURES / "tfl/stoppoint-490000000004D.json").read_text())
    for node in [tree, *tree["children"]]:
        node["commonName"] = name
    return answers(200, json.dumps(tree).encode())


def test_arrivals_name_a_stop_over_its_lookup() -> None:
    # Given a stop whose lookup gave one name
    stops = {"490000000004D": answers(200, b"[]")}
    stoppoints = {"490000000004D": a_stoppoint_reply_naming_the_stop("Old Name")}
    clock = FixedClock(EIGHT_AM)
    with running_feed(stops, stoppoints, clock) as get:
        get()

        # and whose arrivals now give another
        stops["490000000004D"] = recorded("tfl/arrivals-490000000004D.json")
        clock.advance(PAST_THE_CACHE)

        # When the feed refreshes
        (stop,) = get()["buses"]

    # Then the arrivals' values are shown
    assert identity(stop) == ("Woodmere Green", "S", "Eastbury")


def a_stoppoint_reply_without_the_stop() -> Reply:
    """The recorded StopPoint lookup for 490000000004D, with that stop taken out."""
    tree = json.loads((FIXTURES / "tfl/stoppoint-490000000004D.json").read_text())
    tree["children"] = [
        node for node in tree["children"] if node["naptanId"] != "490000000004D"
    ]
    return answers(200, json.dumps(tree).encode())


def a_stoppoint_reply_whose_stop_has(**fields: object) -> Reply:
    """The recorded StopPoint lookup for 490000000004D, with fields of that stop
    replaced."""
    tree = json.loads((FIXTURES / "tfl/stoppoint-490000000004D.json").read_text())
    for node in tree["children"]:
        if node["naptanId"] == "490000000004D":
            node.update(fields)
    return answers(200, json.dumps(tree).encode())


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(answers(503), id="5xx"),
        pytest.param(a_stoppoint_reply_without_the_stop(), id="stop not in its tree"),
        pytest.param(
            a_stoppoint_reply_whose_stop_has(commonName=42), id="numeric name"
        ),
        pytest.param(
            a_stoppoint_reply_whose_stop_has(stopLetter=7), id="numeric letter"
        ),
    ],
)
def test_a_failed_lookup_leaves_the_stop_unnamed_and_is_tried_again(
    failure: Reply,
) -> None:
    # Given a stop with nothing due whose StopPoint lookup fails
    stops = {"490000000004D": answers(200, b"[]")}
    stoppoints = {"490000000004D": failure}
    clock = FixedClock(EIGHT_AM)
    with running_feed(stops, stoppoints, clock) as get:
        # When the feed refreshes
        (failed,) = get()["buses"]

        # Then its arrivals and status are as today and its identity stays null
        assert identity(failed) == (None, None, None)
        assert (failed["status"], failed["arrivals"]) == ("available", [])

        # and the next refresh tries the lookup again
        stoppoints["490000000004D"] = recorded("tfl/stoppoint-490000000004D.json")
        clock.advance(PAST_THE_CACHE)
        (retried,) = get()["buses"]
    assert identity(retried) == ("Woodmere Green", "S", "Eastbury")


def counting(reply: Reply, calls: list[httpx.Request]) -> Reply:
    """reply, recording each request it answers in calls."""

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return reply(request)

    return answer


def test_a_named_stop_is_not_looked_up_again() -> None:
    # Given a stop that has an identity from its lookup
    lookups: list[httpx.Request] = []
    stops = {"490000000004D": answers(200, b"[]")}
    stoppoints = {
        "490000000004D": counting(recorded("tfl/stoppoint-490000000004D.json"), lookups)
    }
    clock = FixedClock(EIGHT_AM)
    with running_feed(stops, stoppoints, clock) as get:
        get()

        # When later refreshes run
        for _ in range(2):
            clock.advance(PAST_THE_CACHE)
            get()

    # Then no further StopPoint lookup is made
    assert len(lookups) == 1


def test_arrivals_with_an_empty_letter_do_not_blank_the_looked_up_one() -> None:
    # Given a stop named by its lookup
    stops = {"490000000004D": answers(200, b"[]")}
    stoppoints = {"490000000004D": recorded("tfl/stoppoint-490000000004D.json")}
    clock = FixedClock(EIGHT_AM)
    with running_feed(stops, stoppoints, clock) as get:
        get()

        # whose arrivals then come with an empty letter, and then stop
        arrivals = json.loads(
            (FIXTURES / "tfl/arrivals-490000000004D.json").read_text()
        )
        for raw in arrivals:
            raw["platformName"] = ""
        stops["490000000004D"] = answers(200, json.dumps(arrivals).encode())
        clock.advance(PAST_THE_CACHE)
        (while_due,) = get()["buses"]
        stops["490000000004D"] = answers(200, b"[]")
        clock.advance(PAST_THE_CACHE)

        # When the feed refreshes
        (stop,) = get()["buses"]

    # Then the stop keeps its looked-up letter, while due and after
    assert identity(while_due) == ("Woodmere Green", "S", "Eastbury")
    assert identity(stop) == ("Woodmere Green", "S", "Eastbury")


def test_a_lookup_never_blanks_what_arrivals_taught() -> None:
    # Given a stop whose arrivals gave a letter and towards but no name, and whose
    # lookup failed
    arrivals = json.loads((FIXTURES / "tfl/arrivals-490000000004D.json").read_text())
    for raw in arrivals:
        raw["stationName"] = ""
    stops = {"490000000004D": answers(200, json.dumps(arrivals).encode())}
    stoppoints = {"490000000004D": answers(503)}
    clock = FixedClock(EIGHT_AM)
    with running_feed(stops, stoppoints, clock) as get:
        get()

        # and whose next lookup names it but gives no letter, while its Arrivals
        # call fails
        tree = json.loads((FIXTURES / "tfl/stoppoint-490000000004D.json").read_text())
        for node in tree["children"]:
            node.pop("stopLetter")
        stoppoints["490000000004D"] = answers(200, json.dumps(tree).encode())
        stops["490000000004D"] = answers(503)
        clock.advance(PAST_THE_CACHE)

        # When the feed refreshes
        (stop,) = get()["buses"]

    # Then it has the looked-up name and keeps the letter its arrivals gave
    assert identity(stop) == ("Woodmere Green", "S", "Eastbury")
