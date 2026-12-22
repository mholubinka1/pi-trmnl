import asyncio
import datetime
import json
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import jsonschema
import pytest

from dashboard_feed.config import Settings
from dashboard_feed.feed import Feed

FIXTURES = Path(__file__).parent / "fixtures"
SCHEMA = json.loads(
    (Path(__file__).parents[1] / "schema" / "dashboard.schema.json").read_text()
)
LONDON = ZoneInfo("Europe/London")
EIGHT_AM = datetime.datetime(2026, 12, 14, 8, 0, tzinfo=LONDON)
STATIONS = ["PHJ", "QXA", "RVL", "WDM"]
# Two two-way stations, two one-way and the tram stop: 7 of the screen's 8 cards.
TWO_WAY = {"PHJ", "QXA"}
STOPS = [
    "490000000001A",
    "490000000002B",
    "490000000003C",
    "490000000004D",
    "490000000005E",
    "940GZZPLHALT",
]

Reply = Callable[[httpx.Request], httpx.Response]


class SettableClock:
    """A clock that stays where it is put."""

    def __init__(self, moment: datetime.datetime) -> None:
        self.moment = moment

    def now(self) -> datetime.datetime:
        return self.moment

    def advance(self, seconds: float) -> None:
        self.moment += datetime.timedelta(seconds=seconds)


def settings(sleep_start: str = "00:30", sleep_end: str = "06:30") -> Settings:
    return Settings.model_validate(
        {
            "tfl": {"app_key": "test-tfl-key"},
            "rail": {"api_key": "test-rail-key"},
            "schedule": {
                "sleep_start": sleep_start,
                "sleep_end": sleep_end,
                "refresh_seconds": 60,
            },
            "boards": [
                {
                    "name": f"Station {crs}",
                    "crs": crs,
                    "directions": [
                        {"label": "Northbound", "destinations": ["NTH"]},
                        {"label": "Southbound", "destinations": ["STH", "SBY"]},
                    ][: 2 if crs in TWO_WAY else 1],
                }
                for crs in STATIONS
            ],
            "bus_stops": [{"naptan_id": stop} for stop in STOPS],
            "weather": {"postcode": "ZZ1 1ZZ", "days": 7},
        }
    )


def recorded(path: str) -> Reply:
    return lambda _: httpx.Response(200, content=(FIXTURES / path).read_bytes())


class Upstream:
    """Rail, TfL, postcodes.io and Open-Meteo as the feed sees them: recorded replies by default,
    any of which a scenario can swap, and a tally of the calls made to each service."""

    def __init__(self, latency: float = 0) -> None:
        self.latency = latency
        self.calls: Counter[str] = Counter()
        self.replies: dict[str, Reply] = {
            **{crs: recorded(f"rail/board-{crs}.json") for crs in STATIONS},
            **{stop: recorded(f"tfl/arrivals-{stop}.json") for stop in STOPS},
            "weather": recorded("open-meteo/forecast.json"),
            "air_quality": recorded("open-meteo/air-quality.json"),
            "postcode": recorded("postcodes-io/ZZ1-1ZZ.json"),
        }

    async def handle(self, request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(self.latency)
        if request.url.host == "api.postcodes.io":
            self.calls["postcode"] += 1
            key = "postcode"
        elif request.url.host == "api.open-meteo.com":
            self.calls["weather"] += 1
            key = "weather"
        elif request.url.host == "air-quality-api.open-meteo.com":
            self.calls["air_quality"] += 1
            key = "air_quality"
        elif request.url.path.startswith("/Line/"):
            # Unrecorded: a scenario about line status is in test_line_status.py.
            self.calls["line_status"] += 1
            return httpx.Response(404)
        elif request.url.path.endswith("/Arrivals"):
            self.calls["tfl"] += 1
            key = request.url.path.split("/")[2]
        elif request.url.host == "api.tfl.gov.uk":
            # A StopPoint lookup: unrecorded, since every recorded stop is named by
            # its arrivals in the same refresh. A tally of 6 across refreshes shows a
            # named stop is never looked up again.
            self.calls["stoppoint"] += 1
            return httpx.Response(404)
        else:
            self.calls["rail"] += 1
            key = request.url.path.rsplit("/", 1)[1]
        return self.replies[key](request)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)


Get = Callable[[], dict[str, Any]]


@contextmanager
def running_feed(
    upstream: Upstream, clock: SettableClock, config: Settings | None = None
) -> Iterator[Get]:
    """A started feed; yields a function that GETs /dashboard.json from it."""
    with Feed(config or settings(), clock, upstream.transport()) as feed:

        def get() -> dict[str, Any]:
            response = feed.get("/dashboard.json")
            assert response.status == 200
            document: dict[str, Any] = json.loads(response.body)
            jsonschema.validate(document, SCHEMA)
            return document

        yield get


def test_two_requests_within_a_minute_share_one_round_of_upstream_calls() -> None:
    # Given a running feed at 08:00
    upstream = Upstream()
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        # When Terminus GETs /dashboard.json now and again 59 s later
        get()
        clock.advance(59)
        get()

    # Then only one call per station and per stop was made
    assert upstream.calls == {
        "rail": 4,
        "tfl": 6,
        "stoppoint": 6,
        "weather": 1,
        "air_quality": 1,
        "line_status": 1,
        "postcode": 1,
    }


def test_concurrent_requests_wait_for_the_same_refresh() -> None:
    # Given a running feed whose upstream takes a moment to answer
    upstream = Upstream(latency=0.2)
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        # When two GETs arrive together, the second while the first is still fetching
        documents: list[dict[str, Any]] = []
        threads = [
            threading.Thread(target=lambda: documents.append(get())) for _ in range(2)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    # Then both are answered from one round of upstream calls
    assert len(documents) == 2
    assert upstream.calls == {
        "rail": 4,
        "tfl": 6,
        "stoppoint": 6,
        "weather": 1,
        "air_quality": 1,
        "line_status": 1,
        "postcode": 1,
    }


def fails(_: httpx.Request) -> httpx.Response:
    return httpx.Response(503)


def test_a_board_that_stops_answering_shows_when_it_last_succeeded() -> None:
    # Given a refresh at 08:00 at which every call succeeds
    upstream = Upstream()
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        get()

        # When a station, a bus stop and the tram stop fail at the next refresh
        for source in ("QXA", "490000000002B", "940GZZPLHALT"):
            upstream.replies[source] = fails
        clock.advance(60)
        document = get()

    # Then each is unavailable and empty, with fetched_at its 08:00 success
    eight_am = "2026-12-14T08:00:00+00:00"
    (rail,) = [board for board in document["rail"] if board["crs"] == "QXA"]
    (bus,) = [s for s in document["buses"] if s["naptan_id"] == "490000000002B"]
    unavailable = [rail, bus, *document["trams"]]
    assert [entry["status"] for entry in unavailable] == ["unavailable"] * 3
    assert [entry["fetched_at"] for entry in unavailable] == [eight_am] * 3
    assert [d["departures"] for d in rail["directions"]] == [[], []]
    assert [entry["arrivals"] for entry in unavailable[1:]] == [[]] * 2
    # And the sources that answered show this refresh
    others = [board for board in document["rail"] if board["crs"] != "QXA"]
    assert {board["fetched_at"] for board in others} == {"2026-12-14T08:01:00+00:00"}


def test_a_board_that_has_never_answered_has_no_fetched_at() -> None:
    # Given a station whose call fails from the start
    upstream = Upstream()
    upstream.replies["QXA"] = fails
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When Terminus GETs /dashboard.json
        document = get()

    # Then that board is unavailable with fetched_at null
    (board,) = [board for board in document["rail"] if board["crs"] == "QXA"]
    assert (board["status"], board["fetched_at"]) == ("unavailable", None)


def minutes(entry: dict[str, Any]) -> list[tuple[str, int]]:
    return [(a["route"], a["minutes"]) for a in entry["arrivals"]]


def test_arrivals_count_down_between_refreshes() -> None:
    # Given a refresh at 08:00, with a 902 at 08:02:10 and trams at 08:03 and 08:06
    upstream = Upstream()
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        get()

        # When Terminus GETs /dashboard.json 40 s later, from the same refresh
        clock.advance(40)
        document = get()

    # Then the minutes are counted from now, not from the refresh
    assert upstream.calls == {
        "rail": 4,
        "tfl": 6,
        "stoppoint": 6,
        "weather": 1,
        "air_quality": 1,
        "line_status": 1,
        "postcode": 1,
    }
    assert minutes(document["buses"][0]) == [("902", 1), ("901", 6)]
    assert [minutes(tram) for tram in document["trams"]] == [
        [("Tram", 2), ("Tram", 5), ("Tram", 14)],
    ]
    assert document["generated_at"] == "2026-12-14T08:00:40+00:00"


def at(hour: int, minute: int, day: int = 14, month: int = 12) -> datetime.datetime:
    return datetime.datetime(2026, month, day, hour, minute, tzinfo=LONDON)


def test_the_feed_makes_no_calls_in_the_quiet_window() -> None:
    # Given a refresh at 00:29, just before the 00:30 sleep start
    upstream = Upstream()
    clock = SettableClock(at(0, 29))
    with running_feed(upstream, clock) as get:
        get()

        # When Terminus GETs /dashboard.json at 03:00
        clock.moment = at(3, 0)
        document = get()

    # Then no upstream call is made, and the last result is served asleep
    assert upstream.calls == {
        "rail": 4,
        "tfl": 6,
        "stoppoint": 6,
        "weather": 1,
        "air_quality": 1,
        "line_status": 1,
        "postcode": 1,
    }
    assert document["asleep"] is True
    assert {board["status"] for board in document["rail"]} == {"available"}
    assert {board["fetched_at"] for board in document["rail"]} == {
        "2026-12-14T00:29:00+00:00"
    }


def test_a_feed_started_in_the_quiet_window_waits_for_morning_to_call() -> None:
    # Given a feed started at 03:00, with nothing fetched yet
    upstream = Upstream()
    with running_feed(upstream, SettableClock(at(3, 0))) as get:
        # When Terminus GETs /dashboard.json
        document = get()

    # Then no upstream call is made, and every board and stop is a placeholder
    assert upstream.calls == {}
    assert document["asleep"] is True
    entries = [*document["rail"], *document["buses"], *document["trams"]]
    assert len(entries) == 4 + 5 + 1
    assert {(e["status"], e["fetched_at"]) for e in entries} == {("unavailable", None)}


def arrivals_expected_at(*times: str) -> Reply:
    """The first bus stop's recorded reply, as one 902 arrival per expected time."""
    first, *_ = json.loads((FIXTURES / "tfl/arrivals-490000000001A.json").read_text())
    arrivals = [{**first, "expectedArrival": f"2026-12-14T{t}Z"} for t in times]
    return lambda _: httpx.Response(200, content=json.dumps(arrivals).encode())


def test_asleep_arrivals_count_down_and_drop_off_two_minutes_after_they_are_due() -> (
    None
):
    # Given a refresh at 00:29 with buses expected at 02:57, 02:58:30 and 03:05
    upstream = Upstream()
    upstream.replies["490000000001A"] = arrivals_expected_at(
        "02:57:00", "02:58:30", "03:05:00"
    )
    clock = SettableClock(at(0, 29))
    with running_feed(upstream, clock) as get:
        get()

        # When Terminus GETs /dashboard.json asleep at 03:00
        clock.moment = at(3, 0)
        stop = get()["buses"][0]

    # Then the bus over 2 minutes past is gone, and the rest count down to Due
    assert [(a["minutes"], a["time"]) for a in stop["arrivals"]] == [
        (0, "Due"),
        (5, "5 min"),
    ]


def test_the_feed_wakes_ten_minutes_before_the_screen() -> None:
    # Given a refresh at 00:29 and the screen sleeping until 06:30
    upstream = Upstream()
    clock = SettableClock(at(0, 29))
    with running_feed(upstream, clock) as get:
        get()

        # When Terminus GETs /dashboard.json at 06:19 and again at 06:20
        clock.moment = at(6, 19)
        still_asleep = get()
        clock.moment = at(6, 20)
        awake = get()

    # Then 06:19 is still quiet, and 06:20 makes fresh calls
    assert still_asleep["asleep"] is True
    assert awake["asleep"] is False
    assert upstream.calls == {
        "rail": 8,
        "tfl": 12,
        "stoppoint": 6,
        "weather": 2,
        "air_quality": 2,
        "line_status": 2,
        "postcode": 1,
    }


UTC = datetime.UTC


@pytest.mark.parametrize(
    ("moment", "asleep"),
    [
        # 29 March 2026: clocks go forward at 01:00 GMT, so 06:20 BST is 05:20 UTC
        pytest.param(datetime.datetime(2026, 3, 29, 0, 29, tzinfo=UTC), False),
        pytest.param(datetime.datetime(2026, 3, 29, 0, 30, tzinfo=UTC), True),
        pytest.param(datetime.datetime(2026, 3, 29, 5, 19, tzinfo=UTC), True),
        pytest.param(datetime.datetime(2026, 3, 29, 5, 20, tzinfo=UTC), False),
        # 25 October 2026: 00:30 BST is 23:30 UTC the day before, and clocks go back
        # at 02:00 BST, so 06:20 GMT is 06:20 UTC
        pytest.param(datetime.datetime(2026, 10, 24, 23, 29, tzinfo=UTC), False),
        pytest.param(datetime.datetime(2026, 10, 24, 23, 30, tzinfo=UTC), True),
        pytest.param(datetime.datetime(2026, 10, 25, 6, 19, tzinfo=UTC), True),
        pytest.param(datetime.datetime(2026, 10, 25, 6, 20, tzinfo=UTC), False),
    ],
)
def test_the_quiet_window_follows_london_time_across_the_clock_changes(
    moment: datetime.datetime, asleep: bool
) -> None:
    # Given a clock-change night, read from a clock that keeps UTC
    with running_feed(Upstream(), SettableClock(moment)) as get:
        # When Terminus GETs /dashboard.json
        document = get()

    # Then the window starts at 00:30 and ends at 06:20 London time
    assert document["asleep"] is asleep


def test_a_clock_set_back_does_not_freeze_the_cache() -> None:
    # Given a refresh at 08:00
    upstream = Upstream()
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        get()

        # When the clock is corrected back an hour and Terminus GETs again
        clock.moment = at(7, 0)
        get()

    # Then the feed refreshes instead of serving 08:00's result for an hour
    assert upstream.calls == {
        "rail": 8,
        "tfl": 12,
        "stoppoint": 6,
        "weather": 2,
        "air_quality": 2,
        "line_status": 2,
        "postcode": 1,
    }


def test_the_repeated_hour_in_october_does_not_pass_for_the_same_minute() -> None:
    # Given a screen that sleeps from 02:30, so the feed is awake through the
    # repeated 01:00-02:00 hour, and a refresh at 01:30 BST
    upstream = Upstream()
    clock = SettableClock(datetime.datetime(2026, 10, 25, 0, 30, tzinfo=UTC))
    with running_feed(upstream, clock, settings("02:30", "07:00")) as get:
        get()

        # When Terminus GETs /dashboard.json at 01:30 GMT, an hour later
        clock.moment = datetime.datetime(2026, 10, 25, 1, 30, tzinfo=UTC)
        get()

    # Then the feed refreshes rather than serving an hour-old result
    assert upstream.calls == {
        "rail": 8,
        "tfl": 12,
        "stoppoint": 6,
        "weather": 2,
        "air_quality": 2,
        "line_status": 2,
        "postcode": 1,
    }


def test_a_slow_refresh_is_shown_as_of_when_it_finishes() -> None:
    # Given a bus 65 s away at 08:00, and an upstream that takes 10 s to answer
    upstream = Upstream()
    clock = SettableClock(EIGHT_AM)
    reply = arrivals_expected_at("08:01:05")

    def slow(request: httpx.Request) -> httpx.Response:
        clock.advance(10)
        return reply(request)

    upstream.replies["490000000001A"] = slow
    with running_feed(upstream, clock) as get:
        # When Terminus GETs /dashboard.json and the refresh ends at 08:00:10
        document = get()

    # Then the bus is shown as it is at 08:00:10: due
    assert document["generated_at"] == "2026-12-14T08:00:10+00:00"
    assert [a["time"] for a in document["buses"][0]["arrivals"]] == ["Due"]


def test_a_stop_whose_arrivals_have_all_gone_by_overnight_keeps_its_identity() -> None:
    # Given a refresh at 00:29 whose buses and trams are all due before 02:50
    upstream = Upstream()
    upstream.replies["490000000001A"] = arrivals_expected_at("01:00:00", "02:50:00")
    tram, *_ = json.loads((FIXTURES / "tfl/arrivals-940GZZPLHALT.json").read_text())
    trams = [{**tram, "expectedArrival": "2026-12-14T01:00:00Z"}]
    upstream.replies["940GZZPLHALT"] = lambda _: httpx.Response(
        200, content=json.dumps(trams).encode()
    )
    clock = SettableClock(at(0, 29))
    with running_feed(upstream, clock) as get:
        get()

        # When Terminus GETs /dashboard.json asleep at 03:00
        clock.moment = at(3, 0)
        document = get()

    # Then the emptied bus stop keeps its stop, letter and towards, and the emptied
    # tram stop its name
    bus = document["buses"][0]
    assert (bus["stop"], bus["letter"], bus["towards"], bus["arrivals"]) == (
        "Placeholder Road",
        "P",
        "Northgate",
        [],
    )
    assert [(t["stop"], t["arrivals"]) for t in document["trams"]] == [
        ("Placeholder Halt", []),
    ]
