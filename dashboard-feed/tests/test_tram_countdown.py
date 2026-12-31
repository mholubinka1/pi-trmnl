"""Tram times from TfL's Countdown feed, for when its Unified API has none."""

import asyncio
import contextlib
import datetime
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import jsonschema
import pytest

from dashboard_feed import countdown as countdown_feed
from dashboard_feed.config import Settings
from dashboard_feed.feed import Feed

FIXTURES = Path(__file__).parent / "fixtures"
SCHEMA = json.loads(
    (Path(__file__).parents[1] / "schema" / "dashboard.schema.json").read_text()
)
EIGHT_AM = datetime.datetime(2026, 12, 14, 8, 0, tzinfo=ZoneInfo("Europe/London"))
TFL_KEY = "test-tfl-key"
HALT = "940GZZPLHALT"
FERNHILL = "940GZZPLFERN"
BUS_STOP = "490000000001A"
STOP_NAMES = {HALT: "Placeholder Halt Tram Stop", FERNHILL: "Fernhill Tram Stop"}
STATION = "PHJ"

Reply = Callable[[httpx.Request], httpx.Response]


class SettableClock:
    """A clock that stays where it is put."""

    def __init__(self) -> None:
        self.moment = EIGHT_AM

    def now(self) -> datetime.datetime:
        return self.moment

    def advance(self, seconds: float) -> None:
        self.moment += datetime.timedelta(seconds=seconds)


def answers(status: int, content: bytes = b"") -> Reply:
    return lambda _: httpx.Response(status, content=content)


def recorded(path: str) -> Reply:
    return answers(200, (FIXTURES / path).read_bytes())


NOTHING_DUE = answers(200, b"[]")


def tram(platform: str, line: str, destination: str, minutes: float) -> list[Any]:
    """One Countdown prediction, minutes after 08:00."""
    expected = EIGHT_AM + datetime.timedelta(minutes=minutes)
    return [1, platform, line, destination, int(expected.timestamp() * 1000)]


def countdown_lists(*rows: list[Any]) -> Reply:
    """Countdown's reply: a JSON array per line, the first its version and time."""
    header = [4, "1.0", int(EIGHT_AM.timestamp() * 1000)]
    return answers(200, "\r\n".join(json.dumps(r) for r in [header, *rows]).encode())


def stop_point(stop: str) -> dict[str, Any]:
    """TfL's StopPoint lookup for a tram stop."""
    return {
        "naptanId": stop,
        "modes": ["tram"],
        "stopType": "NaptanMetroStation",
        "commonName": STOP_NAMES[stop],
    }


class Upstream:
    """TfL's two feeds and the rail feed. Replies are read per call, so a test may
    change them between refreshes."""

    def __init__(self, stops: dict[str, Reply], countdown: Reply) -> None:
        self.stops = stops
        self.countdown = countdown
        self.countdown_seconds = 0.0  # how long Countdown takes to answer
        self.countdown_calls: list[httpx.Request] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.host == "countdown.api.tfl.gov.uk":
            self.countdown_calls.append(request)
            await asyncio.sleep(self.countdown_seconds)
            # The fields come back in this order whatever order they are asked in.
            if (url.path, dict(url.params)) == (
                "/interfaces/ura/instant_V1",
                {
                    "LineName": "T1,T2,T3,T4",
                    "ReturnList": "StopCode2,LineName,DestinationName,EstimatedTime",
                },
            ):
                return self.countdown(request)
        if url.host == "api.tfl.gov.uk" and url.path.endswith("/Arrivals"):
            return self.stops[url.path.split("/")[2]](request)
        if (
            url.host == "api.tfl.gov.uk"
            and (stop := url.path.split("/")[2]) in STOP_NAMES
        ):
            return httpx.Response(200, json=stop_point(stop))
        if url.host == "api1.raildata.org.uk":
            return recorded(f"rail/board-{STATION}.json")(request)
        return httpx.Response(404)


@contextlib.contextmanager
def running_feed(
    upstream: Upstream, clock: SettableClock | None = None
) -> Iterator[Callable[[], dict[str, Any]]]:
    """A running feed for upstream's stops and one station, and a function that GETs
    /dashboard.json from it."""
    settings = Settings.model_validate(
        {
            "tfl": {"app_key": TFL_KEY},
            "rail": {"api_key": "test-rail-key"},
            "schedule": {"refresh_seconds": 60},
            "boards": [
                {
                    "name": "Placeholder Junction",
                    "crs": STATION,
                    "directions": [{"label": "Northbound", "destinations": ["NTH"]}],
                }
            ],
            "bus_stops": [{"naptan_id": stop} for stop in upstream.stops],
            "weather": {"postcode": "ZZ1 1ZZ", "days": 7},
        }
    )
    transport = httpx.MockTransport(upstream.handle)
    with Feed(settings, clock or SettableClock(), transport) as feed:

        def get() -> dict[str, Any]:
            response = feed.get("/dashboard.json")
            assert response.status == 200
            document: dict[str, Any] = json.loads(response.body)
            jsonschema.validate(document, SCHEMA)
            return document

        yield get


def times(entry: dict[str, Any]) -> list[tuple[str, str]]:
    """A tram entry's arrivals as the card shows them."""
    return [(a["time"], a["destination"]) for a in entry["arrivals"]]


def test_a_tram_stop_the_main_feed_has_none_for_shows_its_countdown_trams() -> None:
    # Given the main feed has no trams for a stop, and Countdown has some both ways,
    # one of them just gone, and one at another stop
    upstream = Upstream(
        {HALT: NOTHING_DUE},
        countdown_lists(
            tram("9400ZZPLHALT1", "T2", "Westerton", 9),
            tram("9400ZZPLFERN1", "T3", "Eastbury", 1),
            tram("9400ZZPLHALT2", "T3", "Eastbury", 4),
            tram("9400ZZPLHALT1", "T2", "Westerton", -0.2),
        ),
    )

    # When the dashboard refreshes
    with running_feed(upstream) as get:
        (stop,) = get()["trams"]

    # Then the stop's own trams are shown, both directions together, soonest first,
    # under the name its lookup gave
    assert (stop["stop"], stop["status"]) == (STOP_NAMES[HALT], "available")
    assert stop["fetched_at"] == EIGHT_AM.isoformat()
    assert times(stop) == [
        ("Due", "Westerton"),
        ("4 min", "Eastbury"),
        ("9 min", "Westerton"),
    ]
    assert [a["route"] for a in stop["arrivals"]] == ["T2", "T3", "T2"]


def test_countdown_is_left_alone_while_the_main_feed_has_trams() -> None:
    # Given the main feed has trams for the tram stop, and nothing for a bus stop
    upstream = Upstream(
        {HALT: recorded(f"tfl/arrivals-{HALT}.json"), BUS_STOP: NOTHING_DUE},
        countdown_lists(tram("9400ZZPLHALT1", "T2", "Ashby", 1)),
    )

    # When the dashboard refreshes
    with running_feed(upstream) as get:
        (stop,) = get()["trams"]

    # Then the main feed's trams are shown and Countdown is not asked
    assert times(stop) == [
        ("3 min", "Westerton"),
        ("6 min", "Eastbury"),
        ("15 min", "Westerton"),
    ]
    assert not upstream.countdown_calls


def test_a_tram_stop_whose_main_call_fails_shows_its_countdown_trams() -> None:
    # Given the main feed's call for a tram stop fails, and Countdown has a tram
    upstream = Upstream(
        {HALT: answers(503)},
        countdown_lists(tram("9400ZZPLHALT1", "T2", "Ashby", 5)),
    )

    # When the dashboard refreshes
    with running_feed(upstream) as get:
        (stop,) = get()["trams"]

    # Then Countdown's tram is shown
    assert (stop["status"], times(stop)) == ("available", [("5 min", "Ashby")])


@pytest.mark.parametrize(
    ("main", "status"),
    [
        pytest.param(NOTHING_DUE, "available", id="main feed has none either"),
        pytest.param(answers(503), "unavailable", id="main feed failed"),
    ],
)
def test_no_arrivals_is_believed_only_when_both_feeds_answered(
    main: Reply, status: str
) -> None:
    # Given Countdown answers with no trams for the stop
    upstream = Upstream(
        {HALT: main},
        countdown_lists(tram("9400ZZPLFERN1", "T3", "Eastbury", 1)),
    )

    # When the dashboard refreshes
    with running_feed(upstream) as get:
        (stop,) = get()["trams"]

    # Then the stop has no arrivals, and is available only if the main feed answered
    assert (stop["status"], stop["arrivals"]) == (status, [])


def test_two_tram_stops_and_two_requests_in_a_minute_share_one_countdown_call() -> None:
    # Given the main feed has no trams for two stops, and Countdown has one for each
    upstream = Upstream(
        {HALT: NOTHING_DUE, FERNHILL: NOTHING_DUE},
        countdown_lists(
            tram("9400ZZPLHALT1", "T2", "Westerton", 5),
            tram("9400ZZPLFERN1", "T3", "Eastbury", 7),
        ),
    )
    clock = SettableClock()

    # When the dashboard is requested twice within a minute
    with running_feed(upstream, clock) as get:
        get()
        clock.advance(30)
        stops = get()["trams"]

    # Then each stop shows its own tram, from one Countdown call without TfL's key
    assert [(s["stop"], times(s)) for s in stops] == [
        (STOP_NAMES[HALT], [("4 min", "Westerton")]),
        (STOP_NAMES[FERNHILL], [("6 min", "Eastbury")]),
    ]
    (call,) = upstream.countdown_calls
    assert TFL_KEY not in f"{call.url} {call.headers.raw}"


def times_out(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("no answer", request=request)


def at_fernhill(**replaced: object) -> Reply:
    """Countdown listing one tram at Fernhill, with the named fields replaced."""
    row = tram("9400ZZPLFERN1", "T3", "Eastbury", 5)
    for name, value in replaced.items():
        row[["kind", "code", "line", "destination", "expected"].index(name)] = value
    return countdown_lists(row)


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(times_out, id="timeout"),
        pytest.param(answers(503, b'[4,"1.0",0]'), id="5xx, its body well formed"),
        pytest.param(answers(200, b"<html>not json"), id="HTML"),
        pytest.param(answers(200), id="empty reply"),
        pytest.param(answers(200, b'{"error": "none"}'), id="not a list"),
        pytest.param(answers(200, b'[1, "no version row"]'), id="no version row"),
        pytest.param(answers(200, b"[4]"), id="version row cut short"),
        pytest.param(at_fernhill(kind=0), id="not a prediction"),
        pytest.param(at_fernhill(code=None), id="no stop code"),
        pytest.param(at_fernhill(line=None), id="no line"),
        pytest.param(at_fernhill(destination=None), id="no destination"),
        pytest.param(at_fernhill(expected="soon"), id="malformed time"),
        pytest.param(at_fernhill(expected=True), id="boolean time"),
    ],
)
def test_countdown_failing_leaves_only_the_stops_it_was_asked_for_unavailable(
    failure: Reply,
) -> None:
    # Given a tram stop that showed a tram from Countdown, and one the main feed serves
    upstream = Upstream(
        {
            BUS_STOP: recorded(f"tfl/arrivals-{BUS_STOP}.json"),
            HALT: recorded(f"tfl/arrivals-{HALT}.json"),
            FERNHILL: NOTHING_DUE,
        },
        countdown_lists(tram("9400ZZPLFERN1", "T3", "Eastbury", 7)),
    )
    clock = SettableClock()
    with running_feed(upstream, clock) as get:
        assert times(get()["trams"][1]) == [("7 min", "Eastbury")]

        # and Countdown now failing
        upstream.countdown = failure
        clock.advance(61)

        # When the dashboard refreshes
        document = get()

    # Then the stop is unavailable, named, and dated by its last update
    halt, fernhill = document["trams"]
    assert (fernhill["stop"], fernhill["status"]) == (
        STOP_NAMES[FERNHILL],
        "unavailable",
    )
    assert (fernhill["fetched_at"], fernhill["arrivals"]) == (EIGHT_AM.isoformat(), [])
    # and the other tram stop, the bus stop and rail are intact
    others = [halt, *document["buses"], *document["rail"]]
    assert [entry["status"] for entry in others] == ["available"] * 3
    assert halt["arrivals"]


def test_a_countdown_reply_past_its_deadline_is_not_waited_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given a short deadline, and Countdown taking longer than it to answer
    monkeypatch.setattr(countdown_feed, "DEADLINE_SECONDS", 0.05)
    upstream = Upstream(
        {HALT: NOTHING_DUE},
        countdown_lists(tram("9400ZZPLHALT1", "T2", "Ashby", 5)),
    )
    upstream.countdown_seconds = 1

    # When the dashboard refreshes
    with running_feed(upstream) as get:
        (stop,) = get()["trams"]

    # Then the stop is unavailable
    assert (stop["status"], stop["arrivals"]) == ("unavailable", [])
