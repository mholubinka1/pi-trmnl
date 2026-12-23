import asyncio
import datetime
import json
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import jsonschema
import pytest

from dashboard_feed import line_status
from dashboard_feed.config import Settings
from dashboard_feed.feed import Feed

FIXTURES = Path(__file__).parent / "fixtures"
SCHEMA = json.loads(
    (Path(__file__).parents[1] / "schema" / "dashboard.schema.json").read_text()
)
LONDON = ZoneInfo("Europe/London")
EIGHT_AM = datetime.datetime(2026, 12, 14, 8, 0, tzinfo=LONDON)
TFL_KEY = "test-tfl-key"
TRAM_STOP = "940GZZPLHALT"
OTHER_STOP = "940GZZPLOTHR"

Reply = Callable[[httpx.Request], httpx.Response]


class SettableClock:
    """A clock that stays where it is put."""

    def __init__(self, moment: datetime.datetime) -> None:
        self.moment = moment

    def now(self) -> datetime.datetime:
        return self.moment

    def advance(self, seconds: float) -> None:
        self.moment += datetime.timedelta(seconds=seconds)


def answers(body: Any) -> Reply:
    return lambda _: httpx.Response(200, content=json.dumps(body).encode())


def disruption(
    description: str = "Minor Delays",
    severity: int = 9,
    periods: tuple[tuple[str, str], ...] = (
        ("2026-12-14T07:00:00Z", "2026-12-14T12:00:00Z"),
    ),
    stops: tuple[str, ...] = (),
    reason: str = "LONDON TRAMS: Minor delays between Placeholder Halt and Eastfield.",
) -> dict[str, Any]:
    """One entry of a TfL line's lineStatuses. TfL lists no stops when the whole line
    is affected, and leaves isNow false on planned work even while it is under way."""
    return {
        "statusSeverity": severity,
        "statusSeverityDescription": description,
        "reason": reason,
        "validityPeriods": [
            {"fromDate": start, "toDate": end, "isNow": False} for start, end in periods
        ],
        "disruption": {
            "category": "PlannedWork",
            "description": reason,
            "affectedRoutes": [],
            "affectedStops": [{"naptanId": stop} for stop in stops],
        },
    }


GOOD_SERVICE = {
    "statusSeverity": 10,
    "statusSeverityDescription": "Good Service",
    "validityPeriods": [],
}


def line(line_id: str, name: str, *statuses: dict[str, Any]) -> dict[str, Any]:
    """One line of TfL's /Line/{ids}/Status answer; Good Service unless told otherwise."""
    return {"id": line_id, "name": name, "lineStatuses": statuses or [GOOD_SERVICE]}


# TfL's search answers with an interchange, or with the rail station itself outside one.
FERNHILL_MATCHES = {
    "matches": [
        {"id": "910GFRNHCMN", "name": "Fernhill Common Rail Station"},
        {"id": "HUBFNH", "name": "Fernhill"},
    ]
}
FERNHILL_HUB = {
    "naptanId": "HUBFNH",
    "stopType": "TransportInterchange",
    "modes": ["bus", "national-rail", "overground"],
    "children": [
        {
            "naptanId": "490G0000FNH",
            "stopType": "NaptanOnstreetBusCoachStopPair",
            "modes": ["bus"],
            "lineModeGroups": [{"modeName": "bus", "lineIdentifier": ["901"]}],
            "children": [],
        },
        {
            "naptanId": "910GFRNHILL",
            "stopType": "NaptanRailStation",
            "modes": ["national-rail", "overground"],
            "lineModeGroups": [
                {"modeName": "national-rail", "lineIdentifier": ["example-rail"]},
                {"modeName": "overground", "lineIdentifier": ["heron"]},
            ],
            "children": [],
        },
    ],
}


def board(operator_code: str = "LO") -> dict[str, Any]:
    """Fernhill's departure board: one train each way, run by operator_code."""
    return {
        "locationName": "Fernhill",
        "crs": "FNH",
        "trainServices": [
            {
                "std": "08:10",
                "etd": "On time",
                "operatorCode": operator_code,
                "destination": [{"locationName": name}],
                "subsequentCallingPoints": [{"callingPoint": [{"crs": crs}]}],
            }
            for name, crs in (("Ashby", "ASB"), ("Westerton", "WTN"))
        ],
    }


class Upstream:
    """TfL and the departure boards as the feed sees them: the status of whichever of
    the given lines the feed asks about, the tram stop's recorded arrivals, and
    Fernhill's board, search and interchange. A scenario can swap a reply; the TfL
    calls other than arrivals are kept."""

    def __init__(self, *lines: dict[str, Any]) -> None:
        self.lines = lines
        self.line_status: Reply = self._asked_lines
        self.board: Reply = answers(board())
        self.search: Reply = answers(FERNHILL_MATCHES)
        self.interchange: Reply = answers(FERNHILL_HUB)
        self.arrivals: Reply = lambda _: httpx.Response(
            200, content=(FIXTURES / f"tfl/arrivals-{TRAM_STOP}.json").read_bytes()
        )
        self.line_status_requests: list[httpx.Request] = []
        self.search_requests: list[httpx.Request] = []

    def _asked_lines(self, request: httpx.Request) -> httpx.Response:
        asked = request.url.path.split("/")[2].split(",")
        return answers([line for line in self.lines if line["id"] in asked])(request)

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "api1.raildata.org.uk":
            return self.board(request)
        if request.url.host != "api.tfl.gov.uk":
            return httpx.Response(404)
        if request.headers.get("app_key") != TFL_KEY or "app_key" in request.url.params:
            return httpx.Response(403)
        if request.url.path.startswith("/Line/"):
            self.line_status_requests.append(request)
            return self.line_status(request)
        if request.url.path.endswith("/Arrivals"):
            return self.arrivals(request)
        if request.url.path == "/StopPoint/Search":
            self.search_requests.append(request)
            return self.search(request)
        if request.url.path == "/StopPoint/HUBFNH":
            return self.interchange(request)
        return httpx.Response(404)


TRAM_ONLY: dict[str, Any] = {"boards": [], "bus_stops": [{"naptan_id": TRAM_STOP}]}
FERNHILL_ONLY: dict[str, Any] = {
    "boards": [
        {
            "name": "Fernhill",
            "crs": "FNH",
            "directions": [
                {"label": "to Ashby", "destinations": ["ASB"]},
                {"label": "to Westerton", "destinations": ["WTN"]},
            ],
        }
    ],
    "bus_stops": [],
}

FERNHILL_AND_TRAM = {**TRAM_ONLY, "boards": FERNHILL_ONLY["boards"]}


def settings(cards: dict[str, Any]) -> Settings:
    return Settings.model_validate(
        {
            "tfl": {"app_key": TFL_KEY},
            "rail": {"api_key": "test-rail-key"},
            "schedule": {
                "sleep_start": "00:30",
                "sleep_end": "06:30",
                "refresh_seconds": 60,
            },
            "weather": {"postcode": "ZZ1 1ZZ", "days": 7},
            **cards,
        }
    )


Get = Callable[[], dict[str, Any]]


@contextmanager
def running_feed(
    upstream: Upstream, clock: SettableClock, cards: dict[str, Any] | None = None
) -> Iterator[Get]:
    """A started feed; yields a function that GETs /dashboard.json from it."""
    transport = httpx.MockTransport(upstream.handle)
    with Feed(settings(cards or TRAM_ONLY), clock, transport) as feed:

        def get() -> dict[str, Any]:
            response = feed.get("/dashboard.json")
            assert response.status == 200
            document: dict[str, Any] = json.loads(response.body)
            jsonschema.validate(document, SCHEMA)
            return document

        yield get


def dashboard(
    upstream: Upstream,
    moment: datetime.datetime = EIGHT_AM,
    cards: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One GET of /dashboard.json at moment."""
    with running_feed(upstream, SettableClock(moment), cards) as get:
        return get()


def test_a_tram_stop_in_a_current_disruption_carries_tfls_status() -> None:
    # Given a disruption under way that lists the tram stop
    upstream = Upstream(line("tram", "Tram", disruption(stops=(TRAM_STOP,))))

    # When Terminus GETs /dashboard.json
    (tram,) = dashboard(upstream)["trams"]

    # Then the tram stop has TfL's status, in sentence case
    assert tram["line_status"] == "Minor delays"


def test_a_tram_stop_with_good_service_carries_no_status() -> None:
    # Given only Good Service on the tram line
    upstream = Upstream(line("tram", "Tram"))

    # When Terminus GETs /dashboard.json
    (tram,) = dashboard(upstream)["trams"]

    # Then the tram stop has no status
    assert tram["line_status"] is None


@pytest.mark.parametrize(
    ("stops", "status"),
    [
        pytest.param((OTHER_STOP,), None, id="other stops only"),
        pytest.param((), "Minor delays", id="the whole line"),
    ],
)
def test_a_disruption_applies_to_the_stops_it_lists_or_else_the_whole_line(
    stops: tuple[str, ...], status: str | None
) -> None:
    # Given a disruption under way that lists only another stop, or lists none
    upstream = Upstream(line("tram", "Tram", disruption(stops=stops)))

    # When Terminus GETs /dashboard.json
    (tram,) = dashboard(upstream)["trams"]

    # Then it is the tram stop's status only when it affects the whole line
    assert tram["line_status"] == status


BLANK = "0001-01-01T00:00:00Z"


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param({"fromDate": BLANK, "toDate": BLANK}, id="blank"),
        pytest.param({"fromDate": "soon", "toDate": "later"}, id="no dates"),
        pytest.param({"fromDate": None, "toDate": None}, id="null"),
        pytest.param({"fromDate": "2026-12-14T07:00:00Z"}, id="no end"),
    ],
)
def test_a_period_that_cannot_be_read_leaves_the_others_shown(
    bad: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    # Given a disruption with one period that cannot be read and one under way
    delays = disruption()
    delays["validityPeriods"].insert(0, bad)
    upstream = Upstream(line("tram", "Tram", delays))

    # When Terminus GETs /dashboard.json
    (tram,) = dashboard(upstream)["trams"]

    # Then the tram stop still has its status, and the log says what was skipped
    assert tram["line_status"] == "Minor delays"
    assert "Line status: a period of tram skipped" in caplog.text


def test_the_disruptions_section_has_a_cards_earliest_planned_disruption() -> None:
    # Given two planned disruptions at the tram stop, the later one listed first
    later = disruption(
        "Part Closure",
        severity=5,
        periods=(("2026-12-20T04:30:00Z", "2026-12-20T22:00:00Z"),),
        reason="LONDON TRAMS: Sunday 20 December, no service.",
    )
    earlier = disruption(
        "Reduced Service",
        severity=7,
        periods=(("2026-12-17T10:00:00Z", "2026-12-17T16:00:00Z"),),
        reason="LONDON TRAMS: Thursday 17 December, a reduced service: use buses.",
    )
    upstream = Upstream(line("tram", "Tram", later, earlier))

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then only the earlier one is listed, without TfL's line name prefix, and the
    # tram stop has no status, since neither is under way
    assert document["disruptions"] == [
        {
            "station": "Placeholder Halt",
            "line": "Tram",
            "from": "2026-12-17",
            "to": "2026-12-17",
            "summary": "Thursday 17 December, a reduced service: use buses.",
        }
    ]
    assert document["trams"][0]["line_status"] is None


@pytest.mark.parametrize(
    ("moment", "start", "end", "days"),
    [
        pytest.param(
            EIGHT_AM,
            "2026-12-25T01:30:00Z",
            "2026-12-26T01:29:00Z",
            ("2026-12-25", "2026-12-25"),
            id="until the last trams of one day",
        ),
        pytest.param(
            EIGHT_AM,
            "2026-12-25T01:30:00Z",
            "2026-12-27T04:30:00Z",
            ("2026-12-25", "2026-12-26"),
            id="until the first trams of the day service resumes",
        ),
        pytest.param(
            EIGHT_AM,
            "2026-12-23T00:00:00Z",
            "2026-12-23T01:29:00Z",
            ("2026-12-22", "2026-12-22"),
            id="only after midnight",
        ),
        pytest.param(
            datetime.datetime(2026, 6, 15, 8, 0, tzinfo=LONDON),
            "2026-06-20T00:30:00Z",  # 01:30 in London
            "2026-06-21T00:29:00Z",
            ("2026-06-20", "2026-06-20"),
            id="in summer time",
        ),
        pytest.param(
            datetime.datetime(2026, 6, 15, 8, 0, tzinfo=LONDON),
            "2026-06-19T23:30:00Z",  # 00:30 on the 20th in London
            "2026-06-20T22:00:00Z",
            ("2026-06-20", "2026-06-20"),
            id="from after midnight in summer time",
        ),
        pytest.param(
            EIGHT_AM,
            "2026-12-26T00:00:00Z",
            "2026-12-26T23:59:00Z",
            ("2026-12-26", "2026-12-26"),
            id="from midnight to midnight",
        ),
    ],
)
def test_a_disruptions_days_are_the_days_service_runs_not_calendar_days(
    moment: datetime.datetime, start: str, end: str, days: tuple[str, str]
) -> None:
    # Given a closure whose times fall in the small hours, when the day's last trams
    # still run or before the next day's first
    upstream = Upstream(line("tram", "Tram", disruption(periods=((start, end),))))

    # When Terminus GETs /dashboard.json
    (entry,) = dashboard(upstream, moment)["disruptions"]

    # Then its days are those whose service it stops
    assert (entry["from"], entry["to"]) == days


@pytest.mark.parametrize(
    ("periods", "days"),
    [
        pytest.param(
            (
                ("2026-12-16T22:25:00Z", "2026-12-16T23:59:00Z"),
                ("2026-12-17T00:00:00Z", "2026-12-17T01:29:00Z"),
                ("2026-12-17T22:25:00Z", "2026-12-17T23:30:00Z"),
                ("2026-12-18T22:25:00Z", "2026-12-18T23:30:00Z"),
            ),
            ("2026-12-16", "2026-12-18"),
            id="three evenings running",
        ),
        pytest.param(
            (
                ("2026-12-19T04:30:00Z", "2026-12-21T01:29:00Z"),
                ("2026-12-26T04:30:00Z", "2026-12-28T01:29:00Z"),
            ),
            ("2026-12-19", "2026-12-20"),
            id="two weekends",
        ),
        pytest.param(
            (
                ("2026-12-17T04:30:00Z", "2026-12-20T01:29:00Z"),
                ("2026-12-18T10:00:00Z", "2026-12-18T16:00:00Z"),
            ),
            ("2026-12-17", "2026-12-19"),
            id="one period inside another",
        ),
    ],
)
def test_a_disruption_lists_its_next_run_of_consecutive_days(
    periods: tuple[tuple[str, str], ...], days: tuple[str, str]
) -> None:
    # Given one planned disruption that comes and goes
    upstream = Upstream(line("tram", "Tram", disruption(periods=periods)))

    # When Terminus GETs /dashboard.json
    (entry,) = dashboard(upstream)["disruptions"]

    # Then it is one entry, from its first day to the last before a day without it
    assert (entry["from"], entry["to"]) == days


def test_a_disruption_is_gone_once_it_is_over() -> None:
    # Given a disruption until 08:05 and again on Thursday, shown at 08:00
    delays = disruption(
        periods=(
            ("2026-12-14T07:00:00Z", "2026-12-14T08:05:00Z"),
            ("2026-12-17T07:00:00Z", "2026-12-17T12:00:00Z"),
        )
    )
    upstream = Upstream(line("tram", "Tram", delays))
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        assert get()["trams"][0]["line_status"] == "Minor delays"

        # When Terminus GETs /dashboard.json at 08:10, before TfL is asked again
        clock.advance(10 * 60)
        document = get()

    # Then the tram stop has no status, and only Thursday is listed
    assert len(upstream.line_status_requests) == 1
    assert document["trams"][0]["line_status"] is None
    (entry,) = document["disruptions"]
    assert (entry["from"], entry["to"]) == ("2026-12-17", "2026-12-17")


def test_the_most_severe_disruption_under_way_is_the_status() -> None:
    # Given a reduced service since yesterday and severe delays since this morning
    reduced = disruption(
        "Reduced Service",
        severity=7,
        periods=(("2026-12-13T04:30:00Z", "2026-12-15T01:29:00Z"),),
        reason="LONDON TRAMS: A reduced service.",
    )
    severe = disruption("Severe Delays", severity=6)
    upstream = Upstream(line("tram", "Tram", reduced, severe))

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then the tram stop's status is the worse one, and the earlier one is listed
    assert document["trams"][0]["line_status"] == "Severe delays"
    assert [entry["summary"] for entry in document["disruptions"]] == [
        "A reduced service."
    ]


@pytest.mark.parametrize(
    ("worse", "milder", "status"),
    [
        pytest.param(
            ("Not Running", 16),
            ("Minor Delays", 9),
            "Not running",
            id="not running over minor delays",
        ),
        pytest.param(
            ("Minor Delays", 9),
            ("Special Service", 0),
            "Minor delays",
            id="minor delays over a special service",
        ),
    ],
)
def test_statuses_are_ranked_by_how_bad_they_are_not_by_tfls_number(
    worse: tuple[str, int], milder: tuple[str, int], status: str
) -> None:
    # Given two disruptions under way, the milder one listed first and first by
    # its reason too
    upstream = Upstream(
        line(
            "tram",
            "Tram",
            disruption(*milder, reason="Delays towards Ashby."),
            disruption(*worse, reason="No service towards Westerton."),
        )
    )

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then the tram stop's status is the worse one, which is also the one listed
    assert document["trams"][0]["line_status"] == status
    assert document["disruptions"][0]["summary"] == "No service towards Westerton."


@pytest.mark.parametrize(
    ("description", "severity"),
    [
        pytest.param("Service Closed", 20, id="closed for the night"),
        pytest.param("No Issues", 18, id="no issues"),
        pytest.param("Good Service", 10, id="good service"),
    ],
)
def test_a_status_that_is_no_disruption_is_not_shown(
    description: str, severity: int
) -> None:
    # Given 00:20, and a status under way that TfL does not count as a disruption
    status = disruption(
        description,
        severity=severity,
        periods=(("2026-12-14T00:10:00Z", "2026-12-14T04:00:00Z"),),
        reason="London Trams: Service will resume later this morning.",
    )
    upstream = Upstream(line("tram", "Tram", status))

    # When Terminus GETs /dashboard.json
    document = dashboard(
        upstream, datetime.datetime(2026, 12, 14, 0, 20, tzinfo=LONDON)
    )

    # Then the tram stop has no status and nothing is listed
    assert document["trams"][0]["line_status"] is None
    assert document["disruptions"] == []


def test_line_status_is_asked_for_at_most_every_15_minutes() -> None:
    # Given a disruption under way, shown at 08:00
    upstream = Upstream(line("tram", "Tram", disruption()))
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        get()

        # When Terminus GETs /dashboard.json a second short of 15 minutes later
        clock.advance(15 * 60 - 1)
        (tram,) = get()["trams"]

        # Then the first answer still stands, from one call for the next 14 days,
        # whose end TfL leaves out
        assert tram["line_status"] == "Minor delays"
        (request,) = upstream.line_status_requests
        assert request.url.path == "/Line/tram/Status/2026-12-14/to/2026-12-29"
        assert request.url.params["detail"] == "true"

        # And a second later the feed asks again
        clock.advance(1)
        get()
        assert len(upstream.line_status_requests) == 2


def taking(seconds: float, clock: SettableClock, reply: Reply) -> Reply:
    """The reply, after the clock has moved on by that long."""

    def slow(request: httpx.Request) -> httpx.Response:
        clock.advance(seconds)
        return reply(request)

    return slow


@pytest.mark.parametrize("slow", ["board", "search"])
def test_the_15_minutes_run_from_the_line_status_call_not_the_request(
    slow: str,
) -> None:
    # Given a request at 08:00:00 whose departures or station search take 10 seconds
    clock = SettableClock(EIGHT_AM)
    upstream = Upstream(line("heron", "Heron"))
    quick = getattr(upstream, slow)
    setattr(upstream, slow, taking(10, clock, quick))
    with running_feed(upstream, clock, FERNHILL_ONLY) as get:
        get()
        setattr(upstream, slow, quick)

        # When Terminus GETs /dashboard.json at 08:15:00, then at 08:15:10
        clock.moment = EIGHT_AM + datetime.timedelta(minutes=15)
        get()
        early = len(upstream.line_status_requests)
        clock.advance(10)
        get()

    # Then only the second is 15 minutes after the first line status call
    assert (early, len(upstream.line_status_requests)) == (1, 2)


@pytest.mark.parametrize("slow", ["board", "search"])
def test_no_line_status_call_starts_once_the_quiet_window_has(slow: str) -> None:
    # Given a request 2 seconds before the quiet window, during which the departures
    # or the station search take 5 seconds
    clock = SettableClock(datetime.datetime(2026, 12, 14, 0, 29, 58, tzinfo=LONDON))
    upstream = Upstream(line("heron", "Heron", disruption()))
    setattr(upstream, slow, taking(5, clock, getattr(upstream, slow)))

    # When Terminus GETs /dashboard.json
    with running_feed(upstream, clock, FERNHILL_ONLY) as get:
        document = get()

    # Then the departures show, and neither a station search nor a line status call
    # starts once the window has begun
    assert document["rail"][0]["status"] == "available"
    assert len(upstream.search_requests) == (1 if slow == "search" else 0)
    assert upstream.line_status_requests == []


def test_a_london_overground_station_carries_its_lines_status_and_disruption() -> None:
    # Given Fernhill, served by London Overground, with a part closure under way
    closure = disruption(
        "Part Closure",
        severity=5,
        stops=("910GFRNHILL",),
        reason="HERON LINE: No service between Fernhill and Ashby.",
    )
    upstream = Upstream(line("heron", "Heron", closure))

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream, cards=FERNHILL_ONLY)

    # Then the station has the status, shared by both its directions, and the closure
    # is listed
    (station,) = document["rail"]
    assert station["line_status"] == "Part closure"
    assert document["disruptions"] == [
        {
            "station": "Fernhill",
            "line": "Heron",
            "from": "2026-12-14",
            "to": "2026-12-14",
            "summary": "No service between Fernhill and Ashby.",
        }
    ]

    # And TfL was asked only about its London Overground line
    (search,), (status,) = upstream.search_requests, upstream.line_status_requests
    assert search.url.params["modes"] == "overground"
    assert status.url.path.startswith("/Line/heron/Status/")


@pytest.mark.parametrize(
    "name",
    ["Fernhill Rail Station", "Fern-hill", "FERNHILL"],
)
def test_a_station_tfl_spells_differently_from_the_board_is_still_found(
    name: str,
) -> None:
    # Given a whole-line disruption, and TfL's own spelling of Fernhill
    upstream = Upstream(line("heron", "Heron", disruption()))
    upstream.search = answers({"matches": [{"id": "HUBFNH", "name": name}]})

    # When Terminus GETs /dashboard.json
    (station,) = dashboard(upstream, cards=FERNHILL_ONLY)["rail"]

    # Then the station has its line's status
    assert station["line_status"] == "Minor delays"


def test_a_disruption_of_one_line_leaves_the_cards_on_another_alone() -> None:
    # Given the whole Heron line disrupted, and Good Service on the trams
    upstream = Upstream(line("heron", "Heron", disruption()), line("tram", "Tram"))

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream, cards=FERNHILL_AND_TRAM)

    # Then only Fernhill has a status and a disruption
    assert document["rail"][0]["line_status"] == "Minor delays"
    assert document["trams"][0]["line_status"] is None
    assert [entry["station"] for entry in document["disruptions"]] == ["Fernhill"]


def test_a_disruption_tfl_gives_no_detail_of_is_the_whole_lines() -> None:
    # Given a disruption under way without a reason or affected stops
    bare = disruption()
    del bare["reason"], bare["disruption"]
    upstream = Upstream(line("tram", "Tram", bare))

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then the tram stop has it, described by its status
    assert document["trams"][0]["line_status"] == "Minor delays"
    assert document["disruptions"][0]["summary"] == "Minor delays"


def test_bus_stops_make_no_line_status_call() -> None:
    # Given a bus stop and nothing else
    upstream = Upstream(line("tram", "Tram", disruption()))
    buses_only = {"boards": [], "bus_stops": [{"naptan_id": "490000000002B"}]}

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream, cards=buses_only)

    # Then TfL is not asked how the trams are running
    assert len(document["buses"]) == 1
    assert upstream.line_status_requests == []


@pytest.mark.parametrize("name", [None, 5])
def test_a_board_without_its_stations_name_is_shown_without_a_status(name: Any) -> None:
    # Given a departure board that does not name its station
    upstream = Upstream(line("heron", "Heron", disruption()))
    upstream.board = answers({**board(), "locationName": name})

    # When Terminus GETs /dashboard.json
    (station,) = dashboard(upstream, cards=FERNHILL_ONLY)["rail"]

    # Then its departures show, and TfL is not searched
    assert (station["status"], station["line_status"]) == ("available", None)
    assert upstream.search_requests == []


def test_a_station_is_looked_up_once_its_board_names_it() -> None:
    # Given a departure board with London Overground trains that does not name its
    # station
    upstream = Upstream(line("heron", "Heron", disruption()))
    upstream.board = answers({**board(), "locationName": None})
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock, FERNHILL_ONLY) as get:
        get()

        # When the board names it a minute later
        upstream.board = answers(board())
        clock.advance(60)
        (station,) = get()["rail"]

    # Then the station has its status
    assert station["line_status"] == "Minor delays"


@pytest.mark.parametrize(
    "directions",
    [pytest.param(2, id="both ways"), pytest.param(1, id="one way only")],
)
def test_a_station_without_london_overground_makes_no_tfl_calls(
    directions: int,
) -> None:
    # Given Fernhill, where only another company's trains call
    upstream = Upstream(line("heron", "Heron", disruption()))
    trains = board("XX")
    trains["trainServices"] = trains["trainServices"][:directions]
    upstream.board = answers(trains)

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream, cards=FERNHILL_ONLY)

    # Then TfL is asked neither where it is nor how its lines are running
    assert upstream.search_requests == []
    assert upstream.line_status_requests == []
    assert document["rail"][0]["line_status"] is None
    assert document["disruptions"] == []


def test_another_directions_london_overground_train_does_not_give_a_card_a_status() -> (
    None
):
    # Given Fernhill's trains to its directions are another company's, its one London
    # Overground train calls in neither direction, and the Heron line is disrupted
    upstream = Upstream(line("heron", "Heron", disruption()))
    elsewhere = board()["trainServices"][0]
    elsewhere["subsequentCallingPoints"] = [{"callingPoint": [{"crs": "NRT"}]}]
    trains = board("XX")
    trains["trainServices"].append(elsewhere)
    upstream.board = answers(trains)

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream, cards=FERNHILL_ONLY)

    # Then the card has no status, and TfL is asked nothing about it
    assert upstream.search_requests == []
    assert upstream.line_status_requests == []
    assert document["rail"][0]["line_status"] is None
    assert document["disruptions"] == []


# A departure board leaves its services out when nothing departs.
NO_TRAINS = {"locationName": "Fernhill", "crs": "FNH"}
# Another company's train, which calls in neither of the card's directions.
A_TRAIN_ELSEWHERE = {
    **NO_TRAINS,
    "trainServices": [
        {
            **board("XX")["trainServices"][0],
            "origin": [{"locationName": "Ashby"}],
            "subsequentCallingPoints": [
                {"callingPoint": [{"locationName": "Northerton", "crs": "NRT"}]}
            ],
        }
    ],
}


@pytest.mark.parametrize(
    "trains",
    [
        pytest.param(NO_TRAINS, id="none at all"),
        pytest.param(A_TRAIN_ELSEWHERE, id="none in the card's directions"),
    ],
)
def test_a_london_overground_station_with_no_trains_listed_has_its_status(
    trains: dict[str, Any],
) -> None:
    # Given a feed just started, no trains on Fernhill's card, and its line closed
    upstream = Upstream(line("heron", "Heron", disruption("Suspended", severity=2)))
    upstream.board = answers(trains)

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream, cards=FERNHILL_ONLY)

    # Then the station has the status, and the disruption is listed
    assert document["rail"][0]["line_status"] == "Suspended"
    assert [entry["station"] for entry in document["disruptions"]] == ["Fernhill"]


@pytest.mark.parametrize(
    ("search", "interchange"),
    [
        pytest.param({"matches": []}, FERNHILL_HUB, id="no match of that name"),
        pytest.param(
            FERNHILL_MATCHES,
            {"naptanId": "HUBFNH", "children": []},
            id="no overground lines",
        ),
    ],
)
def test_an_empty_card_tfl_has_no_overground_station_for_is_searched_for_once(
    search: dict[str, Any],
    interchange: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Given Fernhill with no trains listed, which TfL does not have on the Overground
    caplog.set_level("INFO")
    upstream = Upstream(line("heron", "Heron", disruption()))
    upstream.board = answers(NO_TRAINS)
    upstream.search = answers(search)
    upstream.interchange = answers(interchange)
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock, FERNHILL_ONLY) as get:
        get()

        # When Terminus GETs /dashboard.json again 15 minutes later
        clock.advance(15 * 60)
        document = get()

    # Then the card has no status, and TfL was searched once, logged without a warning
    assert document["rail"][0]["line_status"] is None
    assert len(upstream.search_requests) == 1
    logged = [r.levelname for r in caplog.records if "Station Fernhill" in r.message]
    assert logged == ["INFO"]


def fails(_: httpx.Request) -> httpx.Response:
    return httpx.Response(503)


async def never(_: httpx.Request) -> httpx.Response:
    await asyncio.sleep(3600)
    raise AssertionError("unreachable")


def test_an_empty_cards_failed_station_search_is_tried_again() -> None:
    # Given Fernhill with no trains listed, and a station search that fails at 08:00
    upstream = Upstream(line("heron", "Heron", disruption()))
    upstream.board = answers(NO_TRAINS)
    upstream.search = fails
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock, FERNHILL_ONLY) as get:
        assert get()["rail"][0]["line_status"] is None

        # When Terminus GETs /dashboard.json a minute later and again 15 minutes after
        # the failure, with the search now answering
        upstream.search = answers(FERNHILL_MATCHES)
        clock.advance(60)
        get()
        searches_after_a_minute = len(upstream.search_requests)
        clock.advance(14 * 60)
        (station,) = get()["rail"]

    # Then TfL is not searched after a minute, only after 15 minutes, and the station
    # has its status
    assert searches_after_a_minute == 1
    assert station["line_status"] == "Minor delays"


def test_only_another_companys_trains_end_the_status_an_empty_card_had() -> None:
    # Given Fernhill with no trains listed, and its line's status on the card
    upstream = Upstream(line("heron", "Heron", disruption()))
    upstream.board = answers(NO_TRAINS)
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock, FERNHILL_ONLY) as get:
        assert get()["rail"][0]["line_status"] == "Minor delays"

        # When only another company's trains are listed a minute later
        upstream.board = answers(board("XX"))
        clock.advance(60)
        document = get()

    # Then the card has neither the status nor the disruption
    assert document["rail"][0]["line_status"] is None
    assert document["disruptions"] == []


@pytest.mark.parametrize(
    "later",
    [
        pytest.param([NO_TRAINS], id="no trains"),
        pytest.param([NO_TRAINS, board("XX")], id="then another company's"),
    ],
)
def test_a_card_that_has_shown_an_overground_train_keeps_its_status(
    later: list[dict[str, Any]],
) -> None:
    # Given Fernhill, whose card has shown a London Overground train
    upstream = Upstream(line("heron", "Heron", disruption()))
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock, FERNHILL_ONLY) as get:
        get()

        # When its trains are no longer listed
        for trains in later:
            upstream.board = answers(trains)
            clock.advance(60)
            (station,) = get()["rail"]

    # Then the station still has its status
    assert station["line_status"] == "Minor delays"


def test_a_station_seen_with_overground_trains_is_looked_up_until_it_is_found() -> None:
    # Given Fernhill, whose card has shown a London Overground train, not found by TfL
    # then, nor again once its trains are no longer listed
    upstream = Upstream(line("heron", "Heron", disruption()))
    upstream.search = answers({"matches": []})
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock, FERNHILL_ONLY) as get:
        get()
        upstream.board = answers(NO_TRAINS)
        clock.advance(15 * 60)
        get()

        # When TfL has the station 15 minutes later
        upstream.search = answers(FERNHILL_MATCHES)
        clock.advance(15 * 60)
        (station,) = get()["rail"]

    # Then the station has its status
    assert station["line_status"] == "Minor delays"


def test_an_empty_cards_status_outlasts_a_failed_board() -> None:
    # Given Fernhill with no trains listed, and its line's status on the card
    upstream = Upstream(line("heron", "Heron", disruption()))
    upstream.board = answers(NO_TRAINS)
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock, FERNHILL_ONLY) as get:
        get()

        # When the departure board fails a minute later
        upstream.board = fails
        clock.advance(60)
        (station,) = get()["rail"]

    # Then the station still has its status
    assert station["line_status"] == "Minor delays"


def test_a_station_not_found_while_empty_is_searched_for_once_a_train_shows() -> None:
    # Given Fernhill with no trains listed, and no Overground station of that name
    upstream = Upstream(line("heron", "Heron", disruption()))
    upstream.board = answers(NO_TRAINS)
    upstream.search = answers({"matches": []})
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock, FERNHILL_ONLY) as get:
        get()

        # When a London Overground train is listed a minute later, and TfL then has
        # the station
        upstream.board = answers(board())
        upstream.search = answers(FERNHILL_MATCHES)
        clock.advance(60)
        (station,) = get()["rail"]

    # Then the station has its status
    assert station["line_status"] == "Minor delays"


@pytest.mark.parametrize(
    "reply",
    [
        pytest.param(fails, id="an error"),
        pytest.param(answers({"message": "unexpected"}), id="an unexpected answer"),
        pytest.param(
            answers(
                [
                    line(
                        "tram",
                        "Tram",
                        disruption(
                            periods=(("2026-12-14T07:00:00", "2026-12-14T12:00:00"),)
                        ),
                    )
                ]
            ),
            id="a validity period with no time zone",
        ),
        pytest.param(
            answers([line("tram", "Tram", disruption(description=9))]),  # type: ignore[arg-type]
            id="a description that is a number",
        ),
    ],
)
def test_a_failed_line_status_call_leaves_the_departures_alone(reply: Reply) -> None:
    # Given both cards disrupted at 08:00
    whole_line = disruption()
    upstream = Upstream(
        line("heron", "Heron", whole_line), line("tram", "Tram", whole_line)
    )
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock, FERNHILL_AND_TRAM) as get:
        before = get()
        assert len(before["disruptions"]) == 2

        # When the line status call fails 15 minutes later
        upstream.line_status = reply
        clock.advance(15 * 60)
        document = get()

    # Then neither card has a status or a disruption, and both keep their departures
    (station,), (tram,) = document["rail"], document["trams"]
    assert (station["line_status"], tram["line_status"]) == (None, None)
    assert document["disruptions"] == []
    assert (station["status"], tram["status"]) == ("available", "available")
    assert station["directions"] == before["rail"][0]["directions"]


@pytest.mark.parametrize(
    "search",
    [
        pytest.param(fails, id="a failing search"),
        pytest.param(
            answers({"matches": [{"id": "HUBASB", "name": "Ashby"}]}),
            id="no match of that name",
        ),
    ],
)
def test_a_station_tfl_could_not_find_is_looked_up_again_and_then_remembered(
    search: Reply,
) -> None:
    # Given a whole-line disruption, and a station search that finds nothing at 08:00
    upstream = Upstream(line("heron", "Heron", disruption()))
    upstream.search = search
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock, FERNHILL_ONLY) as get:
        assert get()["rail"][0]["line_status"] is None

        # When Terminus GETs /dashboard.json a minute later and again 15 minutes after
        # the failure, with the search now answering
        upstream.search = answers(FERNHILL_MATCHES)
        clock.advance(60)
        get()
        searches_after_a_minute = len(upstream.search_requests)
        clock.advance(14 * 60)
        found = get()
        clock.advance(15 * 60)
        get()

    # Then TfL is not searched after a minute, only after 15 minutes. The station has
    # its status, and is not searched for a third time
    assert searches_after_a_minute == 1
    assert found["rail"][0]["line_status"] == "Minor delays"
    assert len(upstream.search_requests) == 2


def test_a_station_whose_board_failed_has_its_status_at_the_next_refresh() -> None:
    # Given a whole-line disruption, and a departure board that fails at 08:00
    upstream = Upstream(line("heron", "Heron", disruption()))
    upstream.board = fails
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock, FERNHILL_ONLY) as get:
        assert get()["rail"][0]["line_status"] is None

        # When the board answers a minute later
        upstream.board = answers(board())
        clock.advance(60)
        (station,) = get()["rail"]

    # Then the station has its status
    assert station["line_status"] == "Minor delays"


@pytest.mark.parametrize(
    "interchange",
    [
        pytest.param(
            answers({"naptanId": "HUBFNH", "children": []}), id="no overground lines"
        ),
        pytest.param(fails, id="an error"),
        pytest.param(answers([]), id="an unexpected answer"),
    ],
)
def test_a_station_tfl_gave_no_overground_lines_for_is_looked_up_again(
    interchange: Reply,
) -> None:
    # Given a whole-line disruption, and a StopPoint lookup at 08:00 that gives no
    # Overground line
    upstream = Upstream(line("heron", "Heron", disruption()))
    upstream.interchange = interchange
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock, FERNHILL_ONLY) as get:
        assert get()["rail"][0]["line_status"] is None

        # When TfL answers with the line 15 minutes later
        upstream.interchange = answers(FERNHILL_HUB)
        clock.advance(15 * 60)
        (station,) = get()["rail"]

    # Then the station has its status
    assert station["line_status"] == "Minor delays"


@pytest.mark.parametrize(
    ("search", "interchange", "warning"),
    [
        pytest.param(
            {"matches": [{"id": "HUBASB", "name": "Ashby"}]},
            FERNHILL_HUB,
            "Station Fernhill: TfL has no London Overground station of that name",
            id="no match of that name",
        ),
        pytest.param(
            FERNHILL_MATCHES,
            {"naptanId": "HUBFNH", "children": []},
            "Station Fernhill: TfL lists no London Overground lines there",
            id="no overground lines",
        ),
    ],
)
def test_a_station_tfl_cannot_place_is_logged_with_why(
    search: dict[str, Any],
    interchange: dict[str, Any],
    warning: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Given a TfL search or StopPoint answer that does not place Fernhill
    upstream = Upstream()
    upstream.search = answers(search)
    upstream.interchange = answers(interchange)

    # When Terminus GETs /dashboard.json
    dashboard(upstream, cards=FERNHILL_ONLY)

    # Then the log says which it was
    assert warning in caplog.messages


@pytest.mark.parametrize("prefix", ["HERON LINE: ", "Heron: ", "London Tramlink: ", ""])
def test_a_summary_is_tfls_reason_without_the_line_name_it_opens_with(
    prefix: str,
) -> None:
    # Given a disruption whose reason opens with the line's name, or does not
    delays = disruption(reason=f"{prefix}Minor delays towards Ashby.")
    upstream = Upstream(line("heron", "Heron", delays))

    # When Terminus GETs /dashboard.json
    (entry,) = dashboard(upstream, cards=FERNHILL_ONLY)["disruptions"]

    # Then the summary is the reason alone
    assert entry["summary"] == "Minor delays towards Ashby."


def test_a_line_status_call_that_never_finishes_does_not_hold_up_the_departures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given a line status reply that never completes, and a short deadline
    monkeypatch.setattr(line_status, "DEADLINE_SECONDS", 0.1)

    upstream = Upstream()
    upstream.line_status = never  # type: ignore[assignment]

    # When Terminus GETs /dashboard.json
    started = time.monotonic()
    (tram,) = dashboard(upstream)["trams"]

    # Then it is answered soon, with the departures and no status
    assert time.monotonic() - started < 5
    assert (tram["status"], tram["line_status"]) == ("available", None)


def test_a_station_search_that_never_finishes_leaves_the_trams_status_showing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given both lines disrupted, a station search that never completes, and a
    # deadline
    monkeypatch.setattr(line_status, "DEADLINE_SECONDS", 1)
    whole_line = disruption()
    upstream = Upstream(
        line("heron", "Heron", whole_line), line("tram", "Tram", whole_line)
    )
    upstream.search = never  # type: ignore[assignment]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream, cards=FERNHILL_AND_TRAM)

    # Then the tram stop has its status, and the station none
    assert document["trams"][0]["line_status"] == "Minor delays"
    assert document["rail"][0]["line_status"] is None


def test_a_station_search_beside_a_failed_board_is_made_at_most_every_15_minutes() -> (
    None
):
    # Given two stations and no tram: one board fails, and the other shows London
    # Overground but its station search fails
    (fernhill,) = FERNHILL_ONLY["boards"]
    ashby = {**fernhill, "name": "Ashby", "crs": "ASB"}
    upstream = Upstream()
    upstream.board = lambda request: (
        fails(request)
        if request.url.path.endswith("/ASB")
        else answers(board())(request)
    )
    upstream.search = fails
    clock = SettableClock(EIGHT_AM)
    with running_feed(
        upstream, clock, {**FERNHILL_ONLY, "boards": [fernhill, ashby]}
    ) as get:
        get()

        # When Terminus GETs /dashboard.json again a minute later
        clock.advance(60)
        get()

    # Then the station was searched for once
    assert len(upstream.search_requests) == 1


@pytest.mark.parametrize(
    "order",
    [
        pytest.param(1, id="as TfL listed them"),
        pytest.param(-1, id="the other way round"),
    ],
)
def test_the_listed_one_of_two_equal_disruptions_does_not_hang_on_tfls_order(
    order: int,
) -> None:
    # Given two disruptions starting together and as bad as each other
    both = [
        disruption(reason="Delays towards Ashby."),
        disruption(reason="Delays towards Westerton."),
    ]
    upstream = Upstream(line("tram", "Tram", *both[::order]))

    # When Terminus GETs /dashboard.json
    (entry,) = dashboard(upstream)["disruptions"]

    # Then the same one is listed
    assert entry["summary"] == "Delays towards Ashby."


@pytest.mark.parametrize("order", [1, -1])
def test_the_listed_one_of_two_lines_equal_disruptions_does_not_hang_on_tfls_order(
    order: int,
) -> None:
    # Given Fernhill is on two lines, both disrupted alike with no reason given
    upstream = Upstream()
    upstream.interchange = answers(
        {
            "naptanId": "HUBFNH",
            "lineModeGroups": [
                {"modeName": "overground", "lineIdentifier": ["heron", "kestrel"]}
            ],
        }
    )
    both = [
        line("heron", "Heron", disruption(reason="")),
        line("kestrel", "Kestrel", disruption(reason="")),
    ]
    upstream.line_status = answers(both[::order])

    # When Terminus GETs /dashboard.json
    (entry,) = dashboard(upstream, cards=FERNHILL_ONLY)["disruptions"]

    # Then the same line is listed, with its status for want of a reason
    assert (entry["line"], entry["summary"]) == ("Heron", "Minor delays")


@pytest.mark.parametrize("order", [1, -1])
def test_the_listed_end_of_two_otherwise_equal_disruptions_does_not_hang_on_tfls_order(
    order: int,
) -> None:
    # Given two disruptions alike but for the day they end
    both = [
        disruption(periods=(("2026-12-14T07:00:00Z", end),))
        for end in ("2026-12-15T12:00:00Z", "2026-12-17T12:00:00Z")
    ]
    upstream = Upstream(line("tram", "Tram", *both[::order]))

    # When Terminus GETs /dashboard.json
    (entry,) = dashboard(upstream)["disruptions"]

    # Then the earlier end is listed
    assert entry["to"] == "2026-12-15"


def test_a_tram_stop_tfl_gave_no_name_for_is_listed_as_a_tram_stop() -> None:
    # Given a whole-line disruption under way, and a tram stop whose arrivals and
    # StopPoint lookup both fail
    upstream = Upstream(line("tram", "Tram", disruption()))
    upstream.arrivals = fails

    # When Terminus GETs /dashboard.json
    (entry,) = dashboard(upstream)["disruptions"]

    # Then the disruption is listed against "Tram stop"
    assert entry["station"] == "Tram stop"
