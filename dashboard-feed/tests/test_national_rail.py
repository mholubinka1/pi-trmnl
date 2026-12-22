"""National Rail's own feeds: current disruption by station code, and planned work
matched to a station by its own trains. Every place and train company is made up."""

import asyncio
import datetime
import gzip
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

from dashboard_feed import national_rail
from dashboard_feed.config import Settings
from dashboard_feed.feed import Feed

SCHEMA = json.loads(
    (Path(__file__).parents[1] / "schema" / "dashboard.schema.json").read_text()
)
LONDON = ZoneInfo("Europe/London")
EIGHT_AM = datetime.datetime(2026, 12, 14, 8, 0, tzinfo=LONDON)
DISRUPTIONS_KEY = "test-live-key"
KB_KEY = "test-kb-key"
BOARD_PATH = (
    "/1010-live-departure-board-dep1_2/LDBWS/api/20220120/GetDepBoardWithDetails/"
)
DISRUPTIONS_PATH = (
    "/1010-disruptions-experience-api-12_1/stations/disruptions/incidents"
)
KB_PATH = "/1010-knowlegebase-incidents-xml-feed1_0/incidents.xml"  # their spelling

Reply = Callable[[httpx.Request], httpx.Response]


class SettableClock:
    """A clock that stays where it is put."""

    def __init__(self, moment: datetime.datetime) -> None:
        self.moment = moment

    def now(self) -> datetime.datetime:
        return self.moment

    def advance(self, seconds: float) -> None:
        self.moment += datetime.timedelta(seconds=seconds)


def train(origin: str, *calls: str, operator: str = "XA") -> dict[str, Any]:
    """A departure that started at origin and calls next at calls."""
    return {
        "std": "08:10",
        "etd": "On time",
        "operatorCode": operator,
        "origin": [{"locationName": origin}],
        "destination": [{"locationName": calls[-1]}],
        "subsequentCallingPoints": [
            {"callingPoint": [{"locationName": call, "crs": "ASB"} for call in calls]}
        ],
    }


# Fernhill is between Thornwick and Larkfield. North of Thornwick the line divides,
# for Kingsport by way of Ashby, and for Denby Vale.
FERNHILL_TRAINS = [
    train("Harbour Town", "Thornwick", "Ashby", "Kingsport"),
    train("Harbour Town", "Thornwick", "Denby Vale"),
    train("Kingsport", "Larkfield", "Harbour Town"),
]


def live_incident(**changes: Any) -> dict[str, Any]:
    """One incident as the Disruptions API lists it under a station."""
    return {
        "id": "00000000000000000000000000000001",
        "version": "20261214075015",
        "summary": "Reduced Heron line service today",
        "description": "<p>A shortage of train crew means the line is disrupted.</p>",
        "status": "Active",
        "isAlert": False,
        "isPlanned": False,
        "affectedOperators": [{"tocCode": "XA", "tocName": "Example Rail"}],
        "affectedRoutes": [
            {"routeDetails": "<p>Between Kingsport and Harbour Town &amp; Quay </p>"}
        ],
        "startDateTime": "2026-12-14T07:02:00.000+00:00",
        "createdDateTime": "2026-12-14T07:02:15.298Z",
        "lastModifiedDateTime": "2026-12-14T07:50:15.384Z",
        "lastChangedBy": "NRE CMS Editor",
        "disruptionLinks": [],
        **changes,
    }


def planned_work(
    summary: str = "Buses replace trains on Sunday 20 December",
    description: str = "<p>Check before you travel.</p>",
    route: str = "<p>Between Moorside and Eastfield</p>",
    start: str = "2026-12-20T00:00:00.000+00:00",
    end: str | None = "2026-12-20T23:59:00.000+00:00",
    operators: tuple[str, ...] = ("XA",),
    planned: bool = True,
    cleared: str | None = None,
) -> str:
    """One incident as the Knowledgebase lists it."""
    end_time = f"<com:EndTime>{end}</com:EndTime>" if end else ""
    cleared_mark = f"<ClearedIncident>{cleared}</ClearedIncident>" if cleared else ""
    affected = "".join(
        f"<AffectedOperator><OperatorRef>{code}</OperatorRef>"
        f"<OperatorName>Operator {code}</OperatorName></AffectedOperator>"
        for code in operators
    )
    return f"""
  <PtIncident>
    <CreationTime>2026-10-05T07:58:04.514Z</CreationTime>
    <ChangeHistory>
      <com:ChangedBy>NRE CMS Editor</com:ChangedBy>
      <com:LastChangedDate>2026-12-01T14:52:21.946Z</com:LastChangedDate>
    </ChangeHistory>
    <IncidentNumber>00000000000000000000000000000002</IncidentNumber>
    <Version>20261201145221</Version>
    <ValidityPeriod>
      <com:StartTime>{start}</com:StartTime>{end_time}
    </ValidityPeriod>
    <Planned>{str(planned).lower()}</Planned>
    <Summary><![CDATA[{summary}]]></Summary>
    <Description><![CDATA[{description}]]></Description>
    <InfoLinks>
      <InfoLink><Uri>https://example.org/</Uri><Label>Incident detail page</Label></InfoLink>
    </InfoLinks>
    <Affects>
      <Operators>{affected}</Operators>
      <RoutesAffected><![CDATA[{route}]]></RoutesAffected>
    </Affects>{cleared_mark}
    <IncidentPriority>2</IncidentPriority>
  </PtIncident>"""


def knowledgebase(*incidents: str) -> bytes:
    """The Knowledgebase's answer listing the given incidents."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<Incidents xmlns:com="http://nationalrail.co.uk/xml/common"'
        ' xmlns="http://nationalrail.co.uk/xml/incident">'
        f"{''.join(incidents)}\n</Incidents>"
    ).encode()


class Upstream:
    """Rail Data Marketplace as the feed sees it. A scenario can swap a station's
    trains, its incidents or a whole reply; the calls to both new feeds are kept.
    TfL knows nothing unless a scenario says so."""

    def __init__(self) -> None:
        self.names = {"FNH": "Fernhill", "ASH": "Ash"}
        self.trains: dict[str, list[dict[str, Any]]] = {"FNH": FERNHILL_TRAINS}
        self.incidents: dict[str, list[dict[str, Any]]] = {}
        self.disruptions: Reply = self._asked_stations
        self.disruptions_requests: list[httpx.Request] = []
        self.planned: list[str] = []
        self.knowledgebase: Reply = lambda _: httpx.Response(
            200, content=knowledgebase(*self.planned)
        )
        self.knowledgebase_requests: list[httpx.Request] = []
        self.tfl: Reply = lambda _: httpx.Response(404)

    def _asked_stations(self, request: httpx.Request) -> httpx.Response:
        asked = request.url.params["crsCode"].split(",")
        return httpx.Response(
            200,
            json=[
                {"crsCode": crs, "disruptions": self.incidents.get(crs, [])}
                for crs in asked
            ],
        )

    def _board(self, crs: str) -> httpx.Response:
        name = self.names[crs]
        return httpx.Response(
            200,
            json={
                "locationName": name,
                "crs": crs,
                "trainServices": self.trains.get(crs, []),
            },
        )

    def handle(self, request: httpx.Request) -> httpx.Response:
        path, key = request.url.path, request.headers.get("x-apikey")
        if request.url.host == "api.tfl.gov.uk":
            return self.tfl(request)
        if request.url.host != "api1.raildata.org.uk":
            return httpx.Response(404)
        if path.startswith(BOARD_PATH):
            return self._board(path.removeprefix(BOARD_PATH))
        if path == DISRUPTIONS_PATH:
            self.disruptions_requests.append(request)
            return (
                self.disruptions(request)
                if key == DISRUPTIONS_KEY
                else httpx.Response(401)
            )
        if path == KB_PATH:
            self.knowledgebase_requests.append(request)
            return self.knowledgebase(request) if key == KB_KEY else httpx.Response(401)
        return httpx.Response(404)


def station(crs: str, name: str) -> dict[str, Any]:
    return {
        "name": name,
        "crs": crs,
        "directions": [{"label": "All trains", "destinations": ["ASB"]}],
    }


FERNHILL = station("FNH", "Fernhill")
BOTH_KEYS = {"disruptions_api_key": DISRUPTIONS_KEY, "kb_api_key": KB_KEY}

Get = Callable[[], dict[str, Any]]


@contextmanager
def running_feed(
    upstream: Upstream,
    clock: SettableClock,
    keys: dict[str, str] | None = None,
    boards: tuple[dict[str, Any], ...] = (FERNHILL,),
) -> Iterator[Get]:
    """A started feed; yields a function that GETs /dashboard.json from it."""
    settings = Settings.model_validate(
        {
            "tfl": {"app_key": "test-tfl-key"},
            "rail": {
                "api_key": "test-rail-key",
                **(BOTH_KEYS if keys is None else keys),
            },
            "schedule": {
                "sleep_start": "00:30",
                "sleep_end": "06:30",
                "refresh_seconds": 60,
            },
            "weather": {"postcode": "ZZ1 1ZZ", "days": 7},
            "boards": list(boards),
            "bus_stops": [],
        }
    )
    with Feed(settings, clock, httpx.MockTransport(upstream.handle)) as feed:

        def get() -> dict[str, Any]:
            response = feed.get("/dashboard.json")
            assert response.status == 200
            document: dict[str, Any] = json.loads(response.body)
            jsonschema.validate(document, SCHEMA)
            return document

        yield get


def dashboard(
    upstream: Upstream,
    keys: dict[str, str] | None = None,
    boards: tuple[dict[str, Any], ...] = (FERNHILL,),
) -> dict[str, Any]:
    """One GET of /dashboard.json at 08:00."""
    with running_feed(upstream, SettableClock(EIGHT_AM), keys, boards) as get:
        return get()


def test_an_unplanned_incident_at_the_station_is_its_status_and_disruption() -> None:
    # Given an active unplanned incident listed for Fernhill
    upstream = Upstream()
    upstream.incidents["FNH"] = [live_incident()]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then Fernhill's title says so, and the Disruptions section has it with its
    # route text, for today
    assert document["rail"][0]["line_status"] == "Disruption"
    assert document["disruptions"] == [
        {
            "station": "Fernhill",
            "line": "Between Kingsport and Harbour Town & Quay",
            "from": "2026-12-14",
            "to": "2026-12-14",
            "summary": "Reduced Heron line service today",
        }
    ]


OVERGROUND = {"tocCode": "LO", "tocName": "London Overground"}
EXAMPLE_RAIL = {"tocCode": "XA", "tocName": "Example Rail"}


@pytest.mark.parametrize(
    ("operators", "status"),
    [
        pytest.param([OVERGROUND], None, id="London Overground alone"),
        pytest.param([OVERGROUND, EXAMPLE_RAIL], "Disruption", id="another one too"),
    ],
)
def test_an_incident_of_london_overground_alone_is_left_to_tfl(
    operators: list[dict[str, str]], status: str | None
) -> None:
    # Given an unplanned incident at Fernhill that affects London Overground
    upstream = Upstream()
    upstream.incidents["FNH"] = [live_incident(affectedOperators=operators)]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then it is shown only when it affects another train company too
    assert document["rail"][0]["line_status"] == status
    assert len(document["disruptions"]) == (1 if status else 0)


def test_planned_work_that_names_the_station_is_its_next_disruption() -> None:
    # Given planned work next Sunday that names Fernhill
    upstream = Upstream()
    upstream.planned = [
        planned_work(
            "Buses replace trains between Thornwick and Fernhill on Sunday",
            route="<p>Between Kingsport and Harbour Town</p>",
        )
    ]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then the Disruptions section has it with its route text and dates, and the
    # title does not change, since it is not under way
    assert document["disruptions"] == [
        {
            "station": "Fernhill",
            "line": "Between Kingsport and Harbour Town",
            "from": "2026-12-20",
            "to": "2026-12-20",
            "summary": "Buses replace trains between Thornwick and Fernhill on Sunday",
        }
    ]
    assert document["rail"][0]["line_status"] is None


def test_planned_work_across_the_station_is_shown_though_it_is_not_named() -> None:
    # Given planned work between two stops either side of Fernhill, on the way of
    # one train through it, that does not name Fernhill
    upstream = Upstream()
    upstream.planned = [
        planned_work("Buses replace trains between Ashby and Larkfield on Sunday")
    ]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then it is shown for Fernhill
    (disruption,) = document["disruptions"]
    assert disruption["station"] == "Fernhill"
    assert disruption["summary"].startswith("Buses replace trains between Ashby")


def test_work_between_stops_only_separate_trains_reach_is_not_shown() -> None:
    # Given planned work between Ashby and Denby Vale, on the two branches beyond
    # Thornwick: Fernhill has a train to each, but no train runs from one to the other
    upstream = Upstream()
    upstream.planned = [
        planned_work("Buses replace trains between Ashby and Denby Vale on Sunday")
    ]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then it is not shown for Fernhill
    assert document["disruptions"] == []


NOTHING_SAID = "Amended Example Rail service on Sunday 20 December"


@pytest.mark.parametrize(
    ("summary", "description"),
    [
        pytest.param(
            "Buses replace trains between Denby Vale / Ashby and Larkfield / Eastfield",
            "",
            id="a list of places on each side",
        ),
        pytest.param(
            NOTHING_SAID,
            "<p>Engineering work is taking place between Ashby and Larkfield, closing"
            " all lines.</p>",
            id="the engineering work's own sentence",
        ),
        pytest.param(
            NOTHING_SAID,
            "<p><strong>Buses will replace trains between:</strong></p>"
            "<ul><li>Eastfield and Moorside</li><li>Ashby and Larkfield</li></ul>",
            id="a list of stretches",
        ),
        pytest.param(
            NOTHING_SAID,
            "<p>The following stations will be closed:</p>"
            "<ul><li>Eastfield</li><li>Fernhill</li></ul>",
            id="a list of stations",
        ),
        pytest.param(
            NOTHING_SAID,
            "<p>Trains between Kingsport and Harbour Town via Thornwick will be"
            " diverted between Ashby and Eastfield.</p>",
            id="trains diverted away",
        ),
        pytest.param(
            NOTHING_SAID,
            "<p>The 22:15 from Kingsport will terminate at Fernhill.</p>",
            id="a train cut short at the station",
        ),
        pytest.param(
            "Amended 22:15 Kingsport to Larkfield service on Sunday 20 December",
            "",
            id="one timed train across the station",
        ),
    ],
)
def test_planned_work_is_found_however_the_incident_words_it(
    summary: str, description: str
) -> None:
    # Given planned work at or across Fernhill, worded as National Rail does
    upstream = Upstream()
    upstream.planned = [planned_work(summary, description)]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then it is shown for Fernhill
    assert [d["summary"] for d in document["disruptions"]] == [summary]


@pytest.mark.parametrize(
    ("summary", "description", "operators"),
    [
        pytest.param(
            NOTHING_SAID,
            "<p>You can use your ticket at no extra cost on London Bus routes 901 and"
            " 902 between Ashby and Larkfield, and on route 903 to Fernhill.</p>",
            ("XA",),
            id="bus and ticket directions",
        ),
        pytest.param(
            NOTHING_SAID,
            "<p>You can use your ticket on these local buses:</p><ul>"
            "<li>903 for journeys between Fernhill and Thornwick</li></ul>",
            ("XA",),
            id="a list of buses",
        ),
        pytest.param(
            NOTHING_SAID,
            "<p>Trains will run between Ashby and Larkfield as normal.</p>",
            ("XA",),
            id="trains running as normal",
        ),
        pytest.param(
            NOTHING_SAID,
            "<p>The 23:45 Kingsport to Harbour Town service will divert between Ashby"
            " and Larkfield, and will not call at Thornwick.</p>",
            ("XA",),
            id="one timed train sent another way",
        ),
        pytest.param(
            "Buses replace trains between Ashby and Larkfield via Moorside",
            "",
            ("XA",),
            id="a stretch by another way",
        ),
        pytest.param(
            "Engineering work between Ashby and Larkfield, closing all lines via"
            " Moorside",
            "",
            ("XA",),
            id="another way named later",
        ),
        pytest.param(
            "Buses replace trains between Ashby and Larkfield via Denby Vale",
            "",
            ("XA",),
            id="a stretch by way of another branch",
        ),
        pytest.param(
            "Buses replace trains between Ashby and Larkfield and at Fernhill",
            "",
            ("XB",),
            id="another train company's work",
        ),
    ],
)
def test_planned_work_that_does_not_affect_the_stations_trains_is_not_shown(
    summary: str, description: str, operators: tuple[str, ...]
) -> None:
    # Given planned work that mentions Fernhill or stops either side of it, but
    # does not touch a train that calls there
    upstream = Upstream()
    upstream.planned = [planned_work(summary, description, operators=operators)]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then it is not shown for Fernhill
    assert document["disruptions"] == []


@pytest.mark.parametrize(
    ("named", "shown"),
    [
        pytest.param("at Ashby", False, id="longer word"),
        pytest.param("at Ash Vale", False, id="longer name after"),
        pytest.param("at North Ash", False, id="longer name before"),
        pytest.param("at Ash (Kent)", False, id="another county's"),
        pytest.param("at Ash on Sunday", True, id="its own name"),
        pytest.param("at Ash (most buses)", True, id="a note after"),
        pytest.param("at Ash (Sunday only)", True, id="its days after"),
        pytest.param("at Ash (Sun)", True, id="its days cut short"),
        pytest.param("at Ash Sunday 20 December", True, id="its days, no brackets"),
        pytest.param("via Ash (not calling)", False, id="passed through"),
        pytest.param(
            "via Ash (via Moorside - not calling)", False, id="passed through, by a way"
        ),
        pytest.param("between Thornwick / Ash and Kingsport", True, id="in a list"),
    ],
)
def test_a_station_whose_name_is_part_of_another_is_not_taken_for_it(
    named: str, shown: bool
) -> None:
    # Given planned work that names Ash, or a station whose name includes Ash
    upstream = Upstream()
    upstream.trains = {"ASH": [train("Harbour Town", "Thornwick", "Kingsport")]}
    upstream.planned = [
        planned_work(description=f"<p>Buses will replace trains {named}.</p>")
    ]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream, boards=(station("ASH", "Ash"),))

    # Then only its own name puts the work on Ash's card
    assert bool(document["disruptions"]) == shown


@pytest.mark.parametrize(
    ("live", "status"),
    [
        pytest.param([], "Engineering works", id="planned work alone"),
        pytest.param([live_incident()], "Disruption", id="an unplanned incident too"),
    ],
)
def test_planned_work_under_way_at_the_station_is_its_status(
    live: list[dict[str, Any]], status: str
) -> None:
    # Given planned work at Fernhill under way today, with or without an unplanned
    # incident there
    upstream = Upstream()
    upstream.incidents["FNH"] = live
    upstream.planned = [
        planned_work(
            "Buses replace trains at Fernhill",
            start="2026-12-13T00:00:00.000+00:00",
            end="2026-12-15T23:59:00.000+00:00",
        )
    ]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then the title says it is engineering works, unless something unplanned is wrong
    assert document["rail"][0]["line_status"] == status


TODAY = {
    "start": "2026-12-14T00:00:00.000+00:00",
    "end": "2026-12-14T23:59:00.000+00:00",
}


@pytest.mark.parametrize(
    ("summary", "route"),
    [
        pytest.param(
            "Buses replace trains between Ashby and Kingsport",
            "",
            id="between two of one train's later stops",
        ),
        pytest.param(
            "No trains to / from Eastfield or Kingsport on Monday",
            "",
            id="at one of its later stops",
        ),
        pytest.param(
            "Buses replace trains between Thornwick and Kingsport via Ashby",
            "",
            id="between two of them by way of a third",
        ),
        pytest.param(
            "No trains via Ashby on Monday", "", id="through one of its later stops"
        ),
        pytest.param(
            NOTHING_SAID,
            "<p>Between Ashby and Harbour Town</p><p>Sample Trains to Moorside</p>",
            id="the first of its routes runs through the station",
        ),
        pytest.param(
            NOTHING_SAID,
            "<p>Between Ashby and Harbour Town via Fernhill</p>",
            id="its route alone names the station",
        ),
        pytest.param(
            "Amended Example Rail service on Monday",
            "<p>Example Rail between Kingsport / Eastfield and Harbour Town</p>",
            id="its route alone runs through the station",
        ),
        pytest.param(
            "No trains between Eastfield and Moorside on Monday",
            "<p>Example Rail between Kingsport / Eastfield and Harbour Town</p>",
            id="its route does, though the stretch is not on the station's trains",
        ),
    ],
)
def test_planned_work_further_along_is_listed_but_is_not_the_status(
    summary: str, route: str
) -> None:
    # Given planned work under way beyond Fernhill, on the way of its trains, and
    # nothing at Fernhill itself
    upstream = Upstream()
    upstream.planned = [planned_work(summary, route=route, **TODAY)]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then the Disruptions section has it, and Fernhill's title does not change
    assert [d["summary"] for d in document["disruptions"]] == [summary]
    assert document["rail"][0]["line_status"] is None


def test_later_work_at_the_station_is_listed_before_earlier_work_further_along() -> (
    None
):
    # Given planned work today beyond Fernhill, and next Sunday at Fernhill
    upstream = Upstream()
    upstream.planned = [
        planned_work("Buses replace trains between Ashby and Kingsport", **TODAY),
        planned_work("Buses replace trains at Fernhill"),
    ]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then the work at Fernhill is the one listed
    (disruption,) = document["disruptions"]
    assert disruption["summary"] == "Buses replace trains at Fernhill"


@pytest.mark.parametrize(
    ("key", "status"),
    [
        pytest.param("disruptions_api_key", "Disruption", id="Disruptions API"),
        pytest.param("kb_api_key", "Engineering works", id="Knowledgebase"),
    ],
)
def test_a_feed_without_its_key_is_not_called_and_the_other_still_works(
    key: str, status: str
) -> None:
    # Given both an unplanned incident and planned work under way at Fernhill, but
    # only one feed's key
    upstream = Upstream()
    upstream.incidents["FNH"] = [live_incident()]
    upstream.planned = [planned_work("Buses replace trains at Fernhill", **TODAY)]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream, keys={key: BOTH_KEYS[key]})

    # Then only that feed is called, and what it says is shown
    called = (len(upstream.disruptions_requests), len(upstream.knowledgebase_requests))
    assert called == ((1, 0) if key == "disruptions_api_key" else (0, 1))
    assert document["rail"][0]["line_status"] == status


def test_planned_work_is_still_matched_once_a_closure_empties_the_board() -> None:
    # Given a feed that has seen Fernhill's trains, and work across Fernhill, not
    # naming it, that is announced once no train runs any more
    upstream, clock = Upstream(), SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        get()
        upstream.trains["FNH"] = []
        upstream.planned = [
            planned_work("Buses replace trains between Ashby and Larkfield", **TODAY)
        ]
        clock.advance(15 * 60)

        # When Terminus GETs /dashboard.json
        document = get()

    # Then the work is Fernhill's status
    assert document["rail"][0]["line_status"] == "Engineering works"


def fails(_: httpx.Request) -> httpx.Response:
    return httpx.Response(503)


@pytest.mark.parametrize(
    ("feed", "status"),
    [
        pytest.param("disruptions", "Engineering works", id="Disruptions API"),
        pytest.param("knowledgebase", "Disruption", id="Knowledgebase"),
    ],
)
@pytest.mark.parametrize(
    "reply",
    [
        pytest.param(fails, id="503"),
        pytest.param(
            lambda _: httpx.Response(200, content=b"oops"), id="not its format"
        ),
        pytest.param(
            lambda _: httpx.Response(200, content=b"<Error>Over quota</Error>"),
            id="an error said to be a success",
        ),
    ],
)
def test_one_feeds_failure_leaves_the_other_and_the_departures_alone(
    feed: str, status: str, reply: Reply, caplog: pytest.LogCaptureFixture
) -> None:
    # Given an unplanned incident and planned work at Fernhill, and one feed failing
    upstream = Upstream()
    upstream.incidents["FNH"] = [live_incident()]
    upstream.planned = [planned_work("Buses replace trains at Fernhill", **TODAY)]
    setattr(upstream, feed, reply)

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then the departures and what the other feed says are shown, and neither key is
    # logged
    (fernhill,) = document["rail"]
    assert fernhill["status"] == "available"
    assert fernhill["directions"][0]["departures"]
    assert fernhill["line_status"] == status
    assert "unavailable" in caplog.text
    assert DISRUPTIONS_KEY not in caplog.text
    assert KB_KEY not in caplog.text


@pytest.mark.parametrize(
    ("summary", "cleared", "shown"),
    [
        pytest.param("Buses replace trains at Fernhill", "true", False, id="cleared"),
        pytest.param(
            "Buses replace trains at Fernhill", "false", True, id="not cleared"
        ),
        pytest.param(
            "CANCELLED: Buses replace trains at Fernhill", None, False, id="cancelled"
        ),
    ],
)
def test_planned_work_that_is_cleared_or_cancelled_is_not_shown(
    summary: str, cleared: str | None, shown: bool
) -> None:
    # Given planned work at Fernhill that the Knowledgebase marks as called off
    upstream = Upstream()
    upstream.planned = [planned_work(summary, cleared=cleared)]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then it is not shown
    assert bool(document["disruptions"]) == shown


AT_FERNHILL = planned_work("Buses replace trains at Fernhill")


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param(gzip.compress(knowledgebase(AT_FERNHILL)), id="gzip, not said so"),
        pytest.param(
            knowledgebase(planned_work("Bad", start="soon"), AT_FERNHILL),
            id="another incident with no usable date",
        ),
    ],
)
def test_the_knowledgebases_answer_is_read_as_it_really_comes(answer: bytes) -> None:
    # Given an answer that is gzipped with no header to say so, or that has a faulty
    # incident among the good
    upstream = Upstream()
    upstream.knowledgebase = lambda _: httpx.Response(200, content=answer)

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then the planned work at Fernhill is shown
    (disruption,) = document["disruptions"]
    assert disruption["summary"] == "Buses replace trains at Fernhill"


@pytest.mark.parametrize(
    ("changes", "is_shown"),
    [
        pytest.param({"operators": ("LO",)}, False, id="London Overground's alone"),
        pytest.param({"operators": ("LO", "XA")}, True, id="another company's too"),
        pytest.param(
            {"start": "2026-12-28T07:00:00+00:00", "end": "2026-12-29T00:00:00+00:00"},
            True,
            id="starts within 14 days",
        ),
        pytest.param(
            {"start": "2026-12-28T09:00:00+00:00", "end": "2026-12-29T00:00:00+00:00"},
            False,
            id="starts after 14 days",
        ),
        pytest.param(
            {"start": "2026-12-13T00:00:00+00:00", "end": "2026-12-14T07:00:00+00:00"},
            False,
            id="over",
        ),
        pytest.param({"planned": False}, False, id="unplanned"),
    ],
)
def test_only_national_rails_planned_work_of_the_next_14_days_is_shown(
    changes: dict[str, Any], is_shown: bool
) -> None:
    # Given an incident at Fernhill in the Knowledgebase, and trains of both
    # companies there
    upstream = Upstream()
    upstream.trains["FNH"] = [
        *FERNHILL_TRAINS,
        train("Kingsport", "Ashby", operator="LO"),
    ]
    upstream.planned = [planned_work("Buses replace trains at Fernhill", **changes)]

    # When Terminus GETs /dashboard.json at 08:00 on 14 December
    document = dashboard(upstream)

    # Then it is shown only if TfL does not cover it and it is planned and near
    assert bool(document["disruptions"]) == is_shown


def test_each_feed_is_called_at_most_every_15_minutes_and_never_overnight() -> None:
    # Given a feed that has called both National Rail feeds
    upstream = Upstream()
    clock = SettableClock(EIGHT_AM)

    def calls() -> tuple[int, int]:
        return len(upstream.disruptions_requests), len(upstream.knowledgebase_requests)

    with running_feed(upstream, clock) as get:
        get()
        assert calls() == (1, 1)

        # When Terminus GETs /dashboard.json just before 15 minutes are up
        clock.advance(14 * 60 + 59)
        get()

        # Then neither is called again until they are
        assert calls() == (1, 1)
        clock.advance(1)
        get()
        assert calls() == (2, 2)

        # And neither is called in the quiet window
        clock.moment = datetime.datetime(2026, 12, 15, 3, 0, tzinfo=LONDON)
        get()
        assert calls() == (2, 2)


def test_neither_feed_is_called_once_the_quiet_window_begins_mid_refresh() -> None:
    # Given a refresh that starts before the quiet window, whose departures take
    # until it has begun
    upstream = Upstream()
    clock = SettableClock(datetime.datetime(2026, 12, 15, 0, 29, 55, tzinfo=LONDON))

    def slow(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith(BOARD_PATH):
            clock.moment = datetime.datetime(2026, 12, 15, 0, 30, 5, tzinfo=LONDON)
        return answer(request)

    answer, upstream.handle = upstream.handle, slow  # type: ignore[method-assign]

    # When Terminus GETs /dashboard.json
    with running_feed(upstream, clock) as get:
        get()

    # Then neither National Rail feed is called
    assert upstream.disruptions_requests == upstream.knowledgebase_requests == []


@pytest.mark.parametrize(
    "faulty",
    [
        pytest.param(
            live_incident(affectedRoutes=[{"routeDetails": None}]), id="no route text"
        ),
        pytest.param(live_incident(startDateTime="soon"), id="no usable date"),
        pytest.param({"summary": "Reduced service"}, id="most of it missing"),
    ],
)
def test_an_unplanned_incident_that_cannot_be_read_leaves_the_others_shown(
    faulty: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    # Given two unplanned incidents at Fernhill, the first of which cannot be read
    upstream = Upstream()
    upstream.incidents["FNH"] = [faulty, live_incident()]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then the second is shown, and the log counts the first
    assert document["rail"][0]["line_status"] == "Disruption"
    assert "faulty incidents skipped: 1" in caplog.text


UNDER_WAY_SINCE_SATURDAY = {
    "start": "2026-12-12T00:00:00+00:00",
    "end": "2026-12-16T23:59:00+00:00",
}


def test_an_unplanned_incident_is_listed_before_planned_work_that_began_earlier() -> (
    None
):
    # Given an unplanned incident at Fernhill since today, and planned work there
    # since Saturday
    upstream = Upstream()
    upstream.incidents["FNH"] = [live_incident()]
    upstream.planned = [
        planned_work("Buses replace trains at Fernhill", **UNDER_WAY_SINCE_SATURDAY)
    ]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then the incident is listed, as the one the title is about
    assert document["rail"][0]["line_status"] == "Disruption"
    (disruption,) = document["disruptions"]
    assert disruption["summary"] == "Reduced Heron line service today"


def test_the_earliest_planned_work_at_the_station_is_listed() -> None:
    # Given planned work at Fernhill next Sunday, and since Saturday
    upstream = Upstream()
    upstream.planned = [
        planned_work("Amended trains at Fernhill"),
        planned_work("Buses replace trains at Fernhill", **UNDER_WAY_SINCE_SATURDAY),
    ]

    # When Terminus GETs /dashboard.json
    (disruption,) = dashboard(upstream)["disruptions"]

    # Then the work since Saturday is listed
    assert disruption["summary"] == "Buses replace trains at Fernhill"


@pytest.mark.parametrize(
    "other",
    [
        pytest.param({"summary": "Amended trains at Fernhill"}, id="other summary"),
        pytest.param({"end": "2026-12-27T23:59:00.000+00:00"}, id="other end"),
    ],
)
def test_the_listed_one_of_two_that_start_together_does_not_hang_on_their_order(
    other: dict[str, str],
) -> None:
    # Given two pieces of planned work at Fernhill that start together
    works = [
        planned_work(**{"summary": "Buses replace trains at Fernhill", **changes})
        for changes in ({}, other)
    ]
    listed = []
    for order in (works, works[::-1]):
        upstream = Upstream()
        upstream.planned = order

        # When Terminus GETs /dashboard.json with them in either order
        listed.append(dashboard(upstream)["disruptions"])

    # Then the same one is listed
    assert listed[0] == listed[1]


def test_planned_works_days_are_london_days_in_summer() -> None:
    # Given planned work that starts half an hour after midnight in London, when it
    # is still the day before in UTC
    upstream = Upstream()
    upstream.planned = [
        planned_work(
            "Buses replace trains at Fernhill",
            start="2026-06-20T23:30:00.000+00:00",
            end="2026-06-21T22:59:00.000+00:00",
        )
    ]
    clock = SettableClock(datetime.datetime(2026, 6, 15, 8, 0, tzinfo=LONDON))

    # When Terminus GETs /dashboard.json
    with running_feed(upstream, clock) as get:
        (disruption,) = get()["disruptions"]

    # Then its day is London's
    assert (disruption["from"], disruption["to"]) == ("2026-06-21", "2026-06-21")


def tfl_with_delays_at_fernhill(
    request: httpx.Request, start: str = "2026-12-14T07:00:00Z"
) -> httpx.Response:
    """TfL, with Fernhill on its Heron line, which has delays today from start, by
    default this morning."""
    if request.url.path == "/StopPoint/Search":
        return httpx.Response(
            200, json={"matches": [{"id": "HUBFNH", "name": "Fernhill"}]}
        )
    if request.url.path == "/StopPoint/HUBFNH":
        rail = {
            "naptanId": "910GFRNHILL",
            "stopType": "NaptanRailStation",
            "modes": ["overground"],
            "lineModeGroups": [{"modeName": "overground", "lineIdentifier": ["heron"]}],
            "children": [],
        }
        return httpx.Response(
            200,
            json={
                "naptanId": "HUBFNH",
                "stopType": "TransportInterchange",
                "modes": ["overground"],
                "children": [rail],
            },
        )
    if request.url.path.startswith("/Line/heron/Status/"):
        delays = {
            "statusSeverity": 9,
            "statusSeverityDescription": "Minor Delays",
            "reason": "HERON LINE: Minor delays.",
            "validityPeriods": [{"fromDate": start, "toDate": "2026-12-14T23:59:00Z"}],
        }
        return httpx.Response(
            200, json=[{"id": "heron", "name": "Heron", "lineStatuses": [delays]}]
        )
    return httpx.Response(404)


@pytest.mark.parametrize(
    ("period", "listed"),
    [
        pytest.param(
            UNDER_WAY_SINCE_SATURDAY,
            "Buses replace trains at Fernhill",
            id="National Rail's first",
        ),
        pytest.param({}, "Minor delays.", id="TfL's first"),
    ],
)
def test_a_station_both_cover_has_tfls_status_and_the_earliest_disruption(
    period: dict[str, str], listed: str
) -> None:
    # Given Fernhill, served by London Overground too, with TfL's delays since this
    # morning, and National Rail's planned work since Saturday or next Sunday
    upstream = Upstream()
    upstream.trains["FNH"] = [
        *FERNHILL_TRAINS,
        train("Kingsport", "Ashby", operator="LO"),
    ]
    upstream.tfl = tfl_with_delays_at_fernhill
    upstream.planned = [planned_work("Buses replace trains at Fernhill", **period)]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then the title has TfL's status, and whichever began first is listed
    assert document["rail"][0]["line_status"] == "Minor delays"
    (disruption,) = document["disruptions"]
    assert disruption["summary"] == listed


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"status": "Resolved"}, id="no longer active"),
        pytest.param({"isPlanned": True}, id="planned, so the Knowledgebase's"),
        pytest.param({"summary": 7}, id="its summary not text"),
    ],
)
def test_only_an_active_unplanned_incident_is_taken_from_the_disruptions_api(
    changes: dict[str, Any],
) -> None:
    # Given an incident listed for Fernhill that is not one to show
    upstream = Upstream()
    upstream.incidents["FNH"] = [live_incident(**changes)]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then nothing is said of it
    assert document["rail"][0]["line_status"] is None
    assert document["disruptions"] == []


@pytest.mark.parametrize("feed", ["disruptions", "knowledgebase"])
def test_what_a_feed_last_said_is_dropped_once_it_fails(feed: str) -> None:
    # Given a feed whose incident at Fernhill is shown
    upstream = Upstream()
    if feed == "disruptions":
        upstream.incidents["FNH"] = [live_incident()]
    else:
        upstream.planned = [planned_work("Buses replace trains at Fernhill", **TODAY)]
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        assert get()["disruptions"]

        # When its next call, 15 minutes later, fails
        setattr(upstream, feed, fails)
        clock.advance(15 * 60)
        document = get()

    # Then the incident, which may be over, is no longer shown
    assert document["rail"][0]["line_status"] is None
    assert document["disruptions"] == []


def test_planned_work_with_no_end_lasts_until_it_is_withdrawn() -> None:
    # Given planned work at Fernhill since Saturday, until further notice
    upstream = Upstream()
    upstream.planned = [
        planned_work(
            "Buses replace trains at Fernhill until further notice",
            start="2026-12-12T00:00:00.000+00:00",
            end=None,
        )
    ]

    # When Terminus GETs /dashboard.json on Monday
    document = dashboard(upstream)

    # Then it is still under way
    assert document["rail"][0]["line_status"] == "Engineering works"
    (disruption,) = document["disruptions"]
    assert (disruption["from"], disruption["to"]) == ("2026-12-12", "2026-12-14")


def test_planned_work_is_matched_as_soon_as_a_new_train_is_seen() -> None:
    # Given planned work across Fernhill, seen so far with trains one way only
    upstream = Upstream()
    upstream.trains["FNH"] = FERNHILL_TRAINS[:1]
    upstream.planned = [
        planned_work("Buses replace trains between Ashby and Larkfield")
    ]
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        assert get()["disruptions"] == []

        # When a train the other way is on the board a minute later
        upstream.trains["FNH"] = FERNHILL_TRAINS
        clock.advance(60)
        document = get()

    # Then the work is shown, with no new call to the Knowledgebase
    assert len(document["disruptions"]) == 1
    assert len(upstream.knowledgebase_requests) == 1


NAMELESS_STOP = {"callingPoint": [{"locationName": None, "crs": "ASB"}]}


@pytest.mark.parametrize(
    "fault",
    [
        pytest.param({"subsequentCallingPoints": [NAMELESS_STOP]}, id="unnamed stop"),
        pytest.param({"origin": None}, id="no origin"),
        pytest.param({"origin": [{}]}, id="unnamed origin"),
    ],
)
def test_a_train_with_a_name_missing_is_not_learned_from(
    fault: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    # Given a train at Fernhill with a name missing on the board, among others
    upstream = Upstream()
    upstream.trains["FNH"] = [
        {**train("Harbour Town", "Thornwick", "Ashby"), **fault},
        *FERNHILL_TRAINS,
    ]
    upstream.planned = [
        planned_work("Buses replace trains between Ashby and Larkfield")
    ]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then every departure shows, the other trains still place the work at Fernhill,
    # and the log counts the one
    assert document["rail"][0]["status"] == "available"
    assert len(document["disruptions"]) == 1
    assert "FNH: trains not learned from: 1" in caplog.text


def test_planned_work_with_no_end_that_is_yet_to_start_is_listed_for_its_first_day() -> (
    None
):
    # Given planned work at Fernhill from midnight next Sunday, until further notice
    upstream = Upstream()
    upstream.planned = [planned_work("Buses replace trains at Fernhill", end=None)]

    # When Terminus GETs /dashboard.json
    (disruption,) = dashboard(upstream)["disruptions"]

    # Then it is listed for that Sunday, not for the Saturday before
    assert (disruption["from"], disruption["to"]) == ("2026-12-20", "2026-12-20")


@pytest.mark.parametrize(
    ("name", "place", "is_shown"),
    [
        pytest.param("Ash (Intl)", "Ash International", True, id="spelt out"),
        pytest.param("Ash (Main)", "Ash Main", True, id="without the brackets"),
        pytest.param("Ash (Kent)", "Ash (Kent)", True, id="as the board has it"),
        pytest.param("Ash (Kent)", "Ash", True, id="without the county"),
        pytest.param("Ash (Kent)", "Ash (Surrey)", False, id="another county's"),
        pytest.param("Ash (Kent)", "Ash Vale", False, id="a longer name"),
    ],
)
def test_a_station_is_found_by_its_name_with_or_without_what_the_board_brackets(
    name: str, place: str, is_shown: bool
) -> None:
    # Given a station whose name on its board ends in brackets, and planned work
    # that names it another way, or names another station
    upstream = Upstream()
    upstream.names["ASH"] = name
    upstream.trains["ASH"] = [train("Kingsport", "Moorside")]
    upstream.planned = [planned_work(f"Buses replace trains at {place} on Sunday")]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream, boards=(station("ASH", "Ash"),))

    # Then only work at the station itself is shown
    assert bool(document["disruptions"]) == is_shown


def test_an_incident_now_is_listed_before_tfls_disruption_later_the_same_day() -> None:
    # Given Fernhill, served by London Overground too, with an unplanned incident
    # since this morning and TfL's delays not until 23:00
    upstream = Upstream()
    upstream.trains["FNH"] = [
        *FERNHILL_TRAINS,
        train("Kingsport", "Ashby", operator="LO"),
    ]
    upstream.tfl = lambda request: tfl_with_delays_at_fernhill(
        request, start="2026-12-14T23:00:00Z"
    )
    upstream.incidents["FNH"] = [live_incident()]

    # When Terminus GETs /dashboard.json at 08:00
    document = dashboard(upstream)

    # Then the incident is listed, as the one the title is about
    assert document["rail"][0]["line_status"] == "Disruption"
    (disruption,) = document["disruptions"]
    assert disruption["summary"] == "Reduced Heron line service today"


@pytest.mark.parametrize(
    "beyond",
    [
        pytest.param(["Moorside"], id="as far as the other side"),
        pytest.param(["Moorside", "Ashby"], id="all the way round"),
    ],
)
def test_a_train_by_the_other_side_of_a_loop_is_not_work_at_the_station(
    beyond: list[str],
) -> None:
    # Given Fernhill on one side of a loop from Ashby to Harbour Town, whose trains go
    # on to Moorside on the other side, and a train by that side that will not run
    upstream = Upstream()
    upstream.trains["FNH"] = [
        train("Harbour Town", "Thornwick", "Ashby"),
        train("Ashby", "Larkfield", "Harbour Town"),
        train("Ashby", "Larkfield", "Harbour Town", *beyond),
    ]
    upstream.planned = [
        planned_work(
            "The 23:20 Ashby to Harbour Town (via Moorside) will not run", **TODAY
        )
    ]

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then Fernhill's title does not change
    assert document["rail"][0]["line_status"] is None


@pytest.mark.parametrize(
    "faulty",
    [
        pytest.param({"crsCode": "ASH", "disruptions": None}, id="no list"),
        pytest.param({"disruptions": []}, id="no station"),
    ],
)
def test_a_station_the_disruptions_api_garbles_leaves_the_others_shown(
    faulty: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    # Given an answer whose entry for one station cannot be read, before Fernhill's
    upstream = Upstream()
    fernhill = {"crsCode": "FNH", "disruptions": [live_incident()]}
    upstream.disruptions = lambda _: httpx.Response(200, json=[faulty, fernhill])

    # When Terminus GETs /dashboard.json
    document = dashboard(upstream)

    # Then Fernhill's incident is shown, and the log counts the other
    assert document["rail"][0]["line_status"] == "Disruption"
    assert "faulty stations skipped: 1" in caplog.text


def test_a_new_train_at_one_station_leaves_the_others_work_shown() -> None:
    # Given planned work at Ash, and across Fernhill, seen so far with trains one way
    upstream = Upstream()
    upstream.trains["FNH"] = FERNHILL_TRAINS[:1]
    upstream.trains["ASH"] = [train("Kingsport", "Moorside")]
    upstream.planned = [
        planned_work("Buses replace trains at Ash"),
        planned_work("Buses replace trains between Ashby and Larkfield"),
    ]
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock, boards=(FERNHILL, station("ASH", "Ash"))) as get:
        assert [d["station"] for d in get()["disruptions"]] == ["Ash"]

        # When a train the other way is on Fernhill's board a minute later
        upstream.trains["FNH"] = FERNHILL_TRAINS
        clock.advance(60)
        document = get()

    # Then both stations' work is shown
    assert [d["station"] for d in document["disruptions"]] == ["Fernhill", "Ash"]


async def never(_: httpx.Request) -> httpx.Response:
    await asyncio.sleep(3600)
    raise AssertionError("unreachable")


@pytest.mark.parametrize(
    ("feed", "status"),
    [("disruptions", "Engineering works"), ("knowledgebase", "Disruption")],
)
def test_a_feed_that_never_finishes_does_not_hold_up_the_departures(
    feed: str, status: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given an unplanned incident and planned work at Fernhill, one feed's answer
    # never completing, and a short deadline
    monkeypatch.setattr(national_rail, "DEADLINE_SECONDS", 0.1)
    upstream = Upstream()
    upstream.incidents["FNH"] = [live_incident()]
    upstream.planned = [planned_work("Buses replace trains at Fernhill", **TODAY)]
    setattr(upstream, feed, never)

    # When Terminus GETs /dashboard.json
    started = time.monotonic()
    (fernhill,) = dashboard(upstream)["rail"]

    # Then it is answered soon, with the departures and what the other feed says
    assert time.monotonic() - started < 5
    assert (fernhill["status"], fernhill["line_status"]) == ("available", status)


def test_planned_works_separate_routes_are_kept_apart() -> None:
    # Given planned work at Fernhill on two routes, each its own paragraph
    upstream = Upstream()
    upstream.planned = [
        planned_work(
            "Buses replace trains at Fernhill",
            route="<p>Example Rail to Ashby</p>\n<p>Sample Trains to Moorside</p>",
        )
    ]

    # When Terminus GETs /dashboard.json
    (disruption,) = dashboard(upstream)["disruptions"]

    # Then its route text does not run one into the next
    assert disruption["line"] == "Example Rail to Ashby; Sample Trains to Moorside"
