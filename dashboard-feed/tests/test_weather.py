import datetime
import json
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
BUS_STOP = "490000000001A"

Reply = Callable[[httpx.Request], httpx.Response]


class SettableClock:
    """A clock that stays where it is put."""

    def __init__(self, moment: datetime.datetime) -> None:
        self.moment = moment

    def now(self) -> datetime.datetime:
        return self.moment

    def advance(self, seconds: float) -> None:
        self.moment += datetime.timedelta(seconds=seconds)


def settings(
    days: int = 3, sleep_start: str = "00:30", sleep_end: str = "06:30"
) -> Settings:
    return Settings.model_validate(
        {
            "tfl": {"app_key": "test-tfl-key"},
            "rail": {"api_key": "test-rail-key"},
            "schedule": {
                "sleep_start": sleep_start,
                "sleep_end": sleep_end,
                "refresh_seconds": 60,
            },
            "boards": [],
            "bus_stops": [{"naptan_id": BUS_STOP}],
            "weather": {"latitude": 51.5, "longitude": 0.0, "days": days},
        }
    )


def forecast(
    current: dict[str, Any] | None = None, daily: dict[str, list[Any]] | None = None
) -> Reply:
    """Open-Meteo's recorded forecast, with any current or daily values replaced,
    cut to the forecast_days the request asks for, as Open-Meteo does."""
    recorded = json.loads((FIXTURES / "open-meteo/forecast.json").read_text())
    recorded["current"].update(current or {})
    recorded["daily"].update(daily or {})

    def reply(request: httpx.Request) -> httpx.Response:
        days = int(request.url.params.get("forecast_days", 7))
        body = {
            **recorded,
            "daily": {
                name: values[:days] for name, values in recorded["daily"].items()
            },
        }
        return httpx.Response(200, content=json.dumps(body).encode())

    return reply


def fails(_: httpx.Request) -> httpx.Response:
    return httpx.Response(503)


class Upstream:
    """Open-Meteo and TfL as the feed sees them: a recorded reply from each, either
    of which a scenario can swap, and the Open-Meteo requests made."""

    def __init__(self) -> None:
        self.weather: Reply = forecast()
        self.tfl: Reply = lambda _: httpx.Response(
            200, content=(FIXTURES / f"tfl/arrivals-{BUS_STOP}.json").read_bytes()
        )
        self.weather_requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.open-meteo.com":
            self.weather_requests.append(request)
            return self.weather(request)
        if request.url.host == "api.tfl.gov.uk":
            return self.tfl(request)
        return httpx.Response(404)


Get = Callable[[], dict[str, Any]]


@contextmanager
def running_feed(
    upstream: Upstream, clock: SettableClock, config: Settings | None = None
) -> Iterator[Get]:
    """A started feed; yields a function that GETs /dashboard.json from it."""
    transport = httpx.MockTransport(upstream.handle)
    with Feed(config or settings(), clock, transport) as feed:

        def get() -> dict[str, Any]:
            response = feed.get("/dashboard.json")
            assert response.status == 200
            document: dict[str, Any] = json.loads(response.body)
            jsonschema.validate(document, SCHEMA)
            return document

        yield get


def test_the_dashboard_shows_the_forecast_for_each_configured_day() -> None:
    # Given Open-Meteo answering with its recorded forecast, and 3 days configured
    upstream = Upstream()
    with running_feed(upstream, SettableClock(EIGHT_AM), settings(days=3)) as get:
        # When Terminus GETs /dashboard.json
        document = get()

    # Then weather has the current conditions and one entry per day, in whole degrees
    assert document["weather"] == {
        "status": "available",
        "fetched_at": "2026-12-14T08:00:00+00:00",
        "stale": False,
        "current": {"temp_c": 6, "icon": "rain"},
        "days": [
            {
                "date": "2026-12-14",
                "high_c": 9,
                "low_c": 3,
                "rain_pct": 85,
                "icon": "rain",
            },
            {
                "date": "2026-12-15",
                "high_c": 7,
                "low_c": 2,
                "rain_pct": 20,
                "icon": "cloudy",
            },
            {
                "date": "2026-12-16",
                "high_c": 6,
                "low_c": -2,
                "rain_pct": 0,
                "icon": "clear",
            },
        ],
    }
    # And the forecast was asked for at the configured location, in local time
    (request,) = upstream.weather_requests
    assert request.url.path == "/v1/forecast"
    params = request.url.params
    assert (params["latitude"], params["longitude"]) == ("51.5", "0.0")
    assert params["timezone"] == "Europe/London"


WMO_ICONS = [
    (0, "clear"),
    (1, "partly_cloudy"),
    (2, "partly_cloudy"),
    (3, "cloudy"),
    (45, "fog"),
    (48, "fog"),
    (51, "drizzle"),
    (53, "drizzle"),
    (55, "drizzle"),
    (56, "drizzle"),
    (57, "drizzle"),
    (61, "rain"),
    (63, "rain"),
    (65, "rain"),
    (66, "rain"),
    (67, "rain"),
    (71, "snow"),
    (73, "snow"),
    (75, "snow"),
    (77, "snow"),
    (80, "rain"),
    (81, "rain"),
    (82, "rain"),
    (85, "snow"),
    (86, "snow"),
    (95, "thunder"),
    (96, "thunder"),
    (99, "thunder"),
]


@pytest.mark.parametrize(("code", "icon"), WMO_ICONS)
def test_each_wmo_weather_code_is_shown_as_its_icon(code: int, icon: str) -> None:
    # Given Open-Meteo forecasting the WMO code for today and now, in daylight
    upstream = Upstream()
    upstream.weather = forecast(
        current={"weather_code": code, "is_day": 1},
        daily={"weather_code": [code] * 7},
    )
    with running_feed(upstream, SettableClock(EIGHT_AM), settings(days=1)) as get:
        # When Terminus GETs /dashboard.json
        weather = get()["weather"]

    # Then the current conditions and the day both show the code's icon
    assert (weather["current"]["icon"], weather["days"][0]["icon"]) == (icon, icon)


def test_a_day_with_no_chance_of_rain_reported_shows_no_rain_chance() -> None:
    # Given Open-Meteo reporting no rain probability for today
    upstream = Upstream()
    upstream.weather = forecast(
        daily={"precipitation_probability_max": [None, 20, 0, 0, 0, 0, 0]}
    )
    with running_feed(upstream, SettableClock(EIGHT_AM), settings(days=3)) as get:
        # When Terminus GETs /dashboard.json
        weather = get()["weather"]

    # Then the forecast is still available, with no rain chance for today
    assert weather["status"] == "available"
    assert weather["days"][0]["rain_pct"] is None


def test_a_clear_night_has_its_own_icon_but_the_days_do_not() -> None:
    # Given Open-Meteo forecasting clear skies now, after dark, and today
    upstream = Upstream()
    upstream.weather = forecast(
        current={"weather_code": 0, "is_day": 0}, daily={"weather_code": [0] * 7}
    )
    with running_feed(upstream, SettableClock(EIGHT_AM), settings(days=1)) as get:
        # When Terminus GETs /dashboard.json
        weather = get()["weather"]

    # Then now shows the clear night icon, and today the clear day icon
    assert (weather["current"]["icon"], weather["days"][0]["icon"]) == (
        "clear_night",
        "clear",
    )


def test_open_meteo_is_called_at_most_once_every_ten_minutes() -> None:
    # Given a running feed at 08:00
    upstream = Upstream()
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        # When Terminus GETs /dashboard.json every minute until 08:09, then at 08:10
        for _ in range(10):
            get()
            clock.advance(60)
        calls_in_the_first_ten_minutes = len(upstream.weather_requests)
        document = get()

    # Then one forecast served the first ten minutes, and 08:10 fetched the next
    assert calls_in_the_first_ten_minutes == 1
    assert len(upstream.weather_requests) == 2
    assert document["weather"]["fetched_at"] == "2026-12-14T08:10:00+00:00"


def test_a_failed_fetch_keeps_the_last_forecast_marked_stale() -> None:
    # Given a forecast fetched at 08:00
    upstream = Upstream()
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        first = get()["weather"]

        # When Open-Meteo fails at the next fetch, at 08:10
        upstream.weather = fails
        clock.advance(600)
        document = get()

    # Then the 08:00 forecast is served, stale, with its fetched_at
    assert len(upstream.weather_requests) == 2
    assert document["weather"] == {**first, "stale": True}
    assert document["weather"]["fetched_at"] == "2026-12-14T08:00:00+00:00"
    # And the bus stop still shows this refresh's arrivals
    (bus,) = document["buses"]
    assert (bus["status"], bus["fetched_at"]) == (
        "available",
        "2026-12-14T08:10:00+00:00",
    )


def test_a_forecast_is_fresh_again_once_open_meteo_answers_again() -> None:
    # Given a forecast fetched at 08:00 and a failed fetch at 08:10
    upstream = Upstream()
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        get()
        upstream.weather = fails
        clock.advance(600)
        get()

        # When Open-Meteo answers again at 08:20
        upstream.weather = forecast()
        clock.advance(600)
        weather = get()["weather"]

    # Then the 08:20 forecast is served, no longer stale
    assert (weather["stale"], weather["fetched_at"]) == (
        False,
        "2026-12-14T08:20:00+00:00",
    )


def test_weather_is_unavailable_until_open_meteo_first_answers() -> None:
    # Given Open-Meteo failing from the start
    upstream = Upstream()
    upstream.weather = fails
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When Terminus GETs /dashboard.json
        document = get()

    # Then weather is unavailable, with nothing to show
    assert document["weather"] == {
        "status": "unavailable",
        "fetched_at": None,
        "stale": False,
        "current": None,
        "days": [],
    }
    # And the bus stop still shows its arrivals
    (bus,) = document["buses"]
    assert (bus["status"], bus["fetched_at"]) == (
        "available",
        "2026-12-14T08:00:00+00:00",
    )


def test_open_meteo_is_not_called_in_the_quiet_window() -> None:
    # Given a forecast fetched at 00:29, just before the 00:30 sleep start
    upstream = Upstream()
    clock = SettableClock(datetime.datetime(2026, 12, 14, 0, 29, tzinfo=LONDON))
    with running_feed(upstream, clock) as get:
        get()

        # When Terminus GETs /dashboard.json at 03:00
        clock.moment = datetime.datetime(2026, 12, 14, 3, 0, tzinfo=LONDON)
        document = get()

    # Then no further call is made, and the 00:29 forecast is served as it is
    assert len(upstream.weather_requests) == 1
    assert document["asleep"] is True
    weather = document["weather"]
    assert (weather["status"], weather["stale"], weather["fetched_at"]) == (
        "available",
        False,
        "2026-12-14T00:29:00+00:00",
    )


def test_a_failed_fetch_in_the_repeated_october_hour_is_still_stale() -> None:
    # Given a screen that sleeps from 02:30, so the feed is awake through the
    # repeated 01:00-02:00 hour, and a forecast fetched at 01:30 BST
    upstream = Upstream()
    clock = SettableClock(datetime.datetime(2026, 10, 25, 0, 30, tzinfo=datetime.UTC))
    with running_feed(
        upstream, clock, settings(sleep_start="02:30", sleep_end="07:00")
    ) as get:
        get()

        # When Open-Meteo fails at 01:30 GMT, an hour later
        upstream.weather = fails
        clock.moment = datetime.datetime(2026, 10, 25, 1, 30, tzinfo=datetime.UTC)
        weather = get()["weather"]

    # Then the 01:30 BST forecast is served, stale
    assert len(upstream.weather_requests) == 2
    assert (weather["stale"], weather["fetched_at"]) == (
        True,
        "2026-10-25T01:30:00+01:00",
    )


@pytest.mark.parametrize(
    ("field", "values"),
    [
        pytest.param("time", ["2026-12-14T00:00"] * 7, id="a date with a time"),
        pytest.param("time", [None] * 7, id="no date"),
        pytest.param("precipitation_probability_max", [140] * 7, id="rain over 100"),
        pytest.param("precipitation_probability_max", [-5] * 7, id="rain under 0"),
    ],
)
def test_a_forecast_that_breaks_the_contract_is_unavailable(
    field: str, values: list[Any]
) -> None:
    # Given Open-Meteo answering with a day the schema would refuse
    upstream = Upstream()
    upstream.weather = forecast(daily={field: values})
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When Terminus GETs /dashboard.json
        weather = get()["weather"]

    # Then weather is unavailable rather than served out of contract
    assert (weather["status"], weather["days"]) == ("unavailable", [])
