import asyncio
import datetime
import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import jsonschema
import pytest
from conftest import screen_text
from screen import render

from dashboard_feed import postcode
from dashboard_feed.config import Settings
from dashboard_feed.feed import Feed

FIXTURES = Path(__file__).parent / "fixtures"
SCHEMA = json.loads(
    (Path(__file__).parents[1] / "schema" / "dashboard.schema.json").read_text()
)
LONDON = ZoneInfo("Europe/London")
EIGHT_AM = datetime.datetime(2026, 12, 14, 8, 0, tzinfo=LONDON)
BUS_STOP = "490000000001A"
POSTCODE = "ZZ1 1ZZ"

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
    days: int = 3,
    sleep_start: str = "00:30",
    sleep_end: str = "06:30",
    postcode: str = POSTCODE,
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
            "weather": {"postcode": postcode, "days": days},
        }
    )


def asked_for(
    request: httpx.Request, block: str, recorded: dict[str, Any]
) -> dict[str, Any]:
    """A block of Open-Meteo's answer: its times, and only the values the request
    names, as Open-Meteo gives."""
    names = ["time", "interval", *request.url.params.get(block, "").split(",")]
    return {name: values for name, values in recorded.items() if name in names}


def forecast(
    current: dict[str, Any] | None = None,
    daily: dict[str, list[Any]] | None = None,
    hourly: dict[str, list[Any]] | None = None,
) -> Reply:
    """Open-Meteo's recorded forecast, with any current, daily or hourly values
    replaced, cut to the values and forecast_days the request asks for, as Open-Meteo
    does."""
    recorded = json.loads((FIXTURES / "open-meteo/forecast.json").read_text())
    recorded["current"].update(current or {})
    recorded["daily"].update(daily or {})
    recorded["hourly"].update(hourly or {})

    def reply(request: httpx.Request) -> httpx.Response:
        days = int(request.url.params.get("forecast_days", 7))
        body = {
            **recorded,
            "current": asked_for(request, "current", recorded["current"]),
            "daily": {
                name: values[:days]
                for name, values in asked_for(
                    request, "daily", recorded["daily"]
                ).items()
            },
            "hourly": {
                name: values[: days * 24]
                for name, values in asked_for(
                    request, "hourly", recorded["hourly"]
                ).items()
            },
        }
        return httpx.Response(200, content=json.dumps(body).encode())

    return reply


def air(**current: float | None) -> Reply:
    """Open-Meteo's recorded air quality, with any current values replaced, cut to the
    values the request asks for."""
    recorded = json.loads((FIXTURES / "open-meteo/air-quality.json").read_text())
    recorded["current"].update(current)
    return lambda request: httpx.Response(
        200,
        json={
            **recorded,
            "current": asked_for(request, "current", recorded["current"]),
        },
    )


def fails(_: httpx.Request) -> httpx.Response:
    return httpx.Response(503)


def located(_: httpx.Request) -> httpx.Response:
    """postcodes.io's recorded answer for the invented postcode ZZ1 1ZZ."""
    return httpx.Response(
        200, content=(FIXTURES / "postcodes-io/ZZ1-1ZZ.json").read_bytes()
    )


class Upstream:
    """postcodes.io, Open-Meteo's forecast and air quality, and TfL as the feed sees
    them: a recorded reply from each, any of which a scenario can swap, and the
    postcodes.io and Open-Meteo requests made."""

    def __init__(self) -> None:
        self.postcode: Reply = located
        self.postcode_requests: list[httpx.Request] = []
        self.weather: Reply = forecast()
        self.tfl: Reply = lambda _: httpx.Response(
            200, content=(FIXTURES / f"tfl/arrivals-{BUS_STOP}.json").read_bytes()
        )
        self.weather_requests: list[httpx.Request] = []
        self.air: Reply = air()
        self.air_requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.postcodes.io":
            self.postcode_requests.append(request)
            return self.postcode(request)
        if request.url.host == "api.open-meteo.com":
            self.weather_requests.append(request)
            return self.weather(request)
        if request.url.host == "air-quality-api.open-meteo.com":
            self.air_requests.append(request)
            return self.air(request)
        if request.url.host == "api.tfl.gov.uk":
            return self.tfl(request)
        return httpx.Response(404)


def assert_postcode_not_in(text: str) -> None:
    """The home postcode appears nowhere in text, in any spelling a URL gives it."""
    for spelling in (POSTCODE, "ZZ11ZZ", "ZZ1%201ZZ", "ZZ1+1ZZ", "1ZZ"):
        assert spelling not in text.upper()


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


def test_the_dashboard_shows_the_forecast_for_the_home_postcode() -> None:
    # Given a weather block with the home postcode and 3 days, and postcodes.io and
    # Open-Meteo answering
    upstream = Upstream()
    with running_feed(upstream, SettableClock(EIGHT_AM), settings(days=3)) as get:
        # When Terminus GETs /dashboard.json
        document = get()

    # Then weather has the current conditions and one entry per day, in whole degrees
    assert document["weather"] == {
        "status": "available",
        "fetched_at": "2026-12-14T08:00:00+00:00",
        "stale": False,
        "current": {"temp_c": 6, "icon": "rain", "conditions": "Light rain"},
        "days": [
            {
                "date": "2026-12-14",
                "high_c": 9,
                "low_c": 3,
                "rain_pct": 85,
                "icon": "rain",
                "conditions": "Light rain",
            },
            {
                "date": "2026-12-15",
                "high_c": 7,
                "low_c": 2,
                "rain_pct": 20,
                "icon": "cloudy",
                "conditions": "Cloudy",
            },
            {
                "date": "2026-12-16",
                "high_c": 6,
                "low_c": -2,
                "rain_pct": 0,
                "icon": "clear",
                "conditions": "Clear",
            },
        ],
        "parts": [
            part("Morning", "06:00", "12:00", 6, 80, "rain", "Light rain"),
            part("Afternoon", "12:00", "18:00", 7, 10, "cloudy", "Cloudy"),
            part("Evening", "18:00", "2026-12-15T00:00", 9, 10, "cloudy", "Cloudy"),
        ],
        "rain_stops_at": "2026-12-14T12:00:00+00:00",
        "uv_index": 1,
        "air_quality": "Fair",
        "pollen": None,
    }
    # And postcodes.io was asked where the postcode is
    (lookup,) = upstream.postcode_requests
    assert lookup.url.path == "/postcodes/ZZ1 1ZZ"
    # And the forecast was asked for in local time
    (request,) = upstream.weather_requests
    assert request.url.path == "/v1/forecast"
    assert request.url.params["timezone"] == "Europe/London"


def part(
    name: str,
    start: str,
    end: str,
    high_c: int,
    rain_pct: int | None,
    icon: str,
    conditions: str,
) -> Any:
    """A part of the day, as /dashboard.json gives it; a bare HH:MM is on 14 December
    2026, in GMT."""

    def local(time: str) -> str:
        return f"{time if 'T' in time else '2026-12-14T' + time}:00+00:00"

    return {
        "name": name,
        "start": local(start),
        "end": local(end),
        "high_c": high_c,
        "rain_pct": rain_pct,
        "icon": icon,
        "conditions": conditions,
    }


def awake_all_night() -> Settings:
    """Settings whose quiet window is a quarter of an hour at 03:30, so the feed
    fetches at any other time of night."""
    return settings(sleep_start="03:30", sleep_end="03:45")


@pytest.mark.parametrize(
    ("time", "names"),
    [
        pytest.param("08:00", ["Morning", "Afternoon", "Evening"], id="08:00"),
        pytest.param("13:00", ["Afternoon", "Evening", "Overnight"], id="13:00"),
        pytest.param("19:00", ["Evening", "Overnight"], id="19:00"),
        pytest.param("02:00", ["Overnight"], id="02:00"),
        pytest.param("06:00", ["Morning", "Afternoon", "Evening"], id="06:00"),
        pytest.param("12:00", ["Afternoon", "Evening", "Overnight"], id="12:00"),
        pytest.param("18:00", ["Evening", "Overnight"], id="18:00"),
        pytest.param("00:00", ["Overnight"], id="00:00"),
    ],
)
def test_today_runs_from_the_part_of_the_day_now_to_the_night_that_ends_it(
    time: str, names: list[str]
) -> None:
    # Given an Open-Meteo forecast with hourly data, and the feed awake all night
    upstream = Upstream()
    hours, minutes = map(int, time.split(":"))
    clock = SettableClock(
        datetime.datetime(2026, 12, 15, hours, minutes, tzinfo=LONDON)
    )
    with running_feed(upstream, clock, awake_all_night()) as get:
        # When Terminus GETs /dashboard.json at that time
        weather = get()["weather"]

    # Then Today lists the part of the day now and up to the next two, stopping at
    # the Overnight that ends today
    assert [p["name"] for p in weather["parts"]] == names


def hourly_on_the_14th(**hours: tuple[float, int | None, int]) -> dict[str, list[Any]]:
    """Open-Meteo's recorded hourly values, with the 14 December slots named by
    their hour, such as h21, given as (temperature, chance of rain, WMO code)."""
    recorded = json.loads((FIXTURES / "open-meteo/forecast.json").read_text())
    hourly = {
        name: list(recorded["hourly"][name])
        for name in ("temperature_2m", "precipitation_probability", "weather_code")
    }
    for slot, (temp, rain, code) in hours.items():
        index = int(slot.removeprefix("h"))
        hourly["temperature_2m"][index] = temp
        hourly["precipitation_probability"][index] = rain
        hourly["weather_code"][index] = code
    return hourly


def test_a_part_shows_its_highest_temperature_and_rain_chance_and_worst_conditions() -> (
    None
):
    # Given the Evening's hours forecasting 12°, 15° and 14°, rain chances of 10%,
    # 60% and 40%, and cloudy then showers
    upstream = Upstream()
    upstream.weather = forecast(
        hourly=hourly_on_the_14th(
            h21=(12.0, 10, 3), h22=(15.0, 60, 81), h23=(14.0, 40, 80)
        )
    )
    clock = SettableClock(datetime.datetime(2026, 12, 14, 21, 0, tzinfo=LONDON))
    with running_feed(upstream, clock) as get:
        # When Terminus GETs /dashboard.json at 21:00
        weather = get()["weather"]

    # Then the Evening shows a high of 15°, 60% and Showers
    assert weather["parts"][0] == part(
        "Evening", "18:00", "2026-12-15T00:00", 15, 60, "rain", "Showers"
    )


def test_a_part_under_way_counts_only_its_hours_from_now_on() -> None:
    # Given a Morning forecast at 20° and 100% rain until 08:00, then 9° and 30%
    upstream = Upstream()
    upstream.weather = forecast(
        hourly=hourly_on_the_14th(
            h06=(20.0, 100, 3), h07=(20.0, 100, 3), h08=(9.0, 30, 3)
        )
    )
    clock = SettableClock(datetime.datetime(2026, 12, 14, 8, 30, tzinfo=LONDON))
    with running_feed(upstream, clock) as get:
        # When Terminus GETs /dashboard.json at 08:30
        weather = get()["weather"]

    # Then the Morning's figures cover the hour under way and the hours after it,
    # not the hours already over
    morning = weather["parts"][0]
    assert (morning["name"], morning["high_c"], morning["rain_pct"]) == (
        "Morning",
        9,
        80,
    )


def test_overnight_in_summer_time_runs_to_six_on_the_next_local_date() -> None:
    # Given an hourly forecast for 14 and 15 July 2026, in British Summer Time
    local_times = [f"2026-07-14T{hour:02d}:00" for hour in range(24)]
    local_times += [f"2026-07-15T{hour:02d}:00" for hour in range(24)]
    local_times += ["2026-07-16T00:00"] * (168 - len(local_times))
    upstream = Upstream()
    upstream.weather = forecast(hourly={"time": local_times})
    # And the feed rendering at 23:30 BST, which is 22:30 on the 14th in UTC
    clock = SettableClock(datetime.datetime(2026, 7, 14, 22, 30, tzinfo=datetime.UTC))
    with running_feed(upstream, clock, awake_all_night()) as get:
        # When Terminus GETs /dashboard.json
        weather = get()["weather"]

    # Then the Overnight after the Evening runs from midnight to 06:00 on the 15th
    assert [(p["name"], p["start"], p["end"]) for p in weather["parts"]] == [
        ("Evening", "2026-07-14T18:00:00+01:00", "2026-07-15T00:00:00+01:00"),
        ("Overnight", "2026-07-15T00:00:00+01:00", "2026-07-15T06:00:00+01:00"),
    ]


def test_a_stale_forecast_leaves_out_a_part_with_no_hours_left() -> None:
    # Given a one-day weather block, so a forecast fetched on the 14th at 08:00
    # holds hours to 23:00 on the 15th, and Open-Meteo failing every fetch after it
    upstream = Upstream()
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock, settings(days=1)) as get:
        get()
        upstream.weather = fails

        # When Terminus GETs /dashboard.json at 19:00 on the 15th
        clock.moment = datetime.datetime(2026, 12, 15, 19, 0, tzinfo=LONDON)
        weather = get()["weather"]

    # Then the stale forecast shows the Evening, and leaves out the Overnight it
    # holds no hours for
    assert weather["stale"] is True
    assert [p["name"] for p in weather["parts"]] == ["Evening"]


TODAY_WET_UNTIL_19 = [61] * 19 + [3] * 5


def test_rain_now_says_when_the_first_dry_hour_today_starts() -> None:
    # Given rain now, and every hour today wet until 19:00, which is dry
    upstream = Upstream()
    upstream.weather = forecast(
        current={"weather_code": 61},
        hourly={"weather_code": TODAY_WET_UNTIL_19 + [3] * 144},
    )
    clock = SettableClock(datetime.datetime(2026, 12, 14, 17, 5, tzinfo=LONDON))
    with running_feed(upstream, clock) as get:
        # When Terminus GETs /dashboard.json
        weather = get()["weather"]

    # Then the rain is expected to stop at 19:00
    assert weather["rain_stops_at"] == "2026-12-14T19:00:00+00:00"


@pytest.mark.parametrize(
    ("current_code", "today"),
    [
        pytest.param(3, TODAY_WET_UNTIL_19, id="dry now"),
        pytest.param(61, [61] * 24, id="wet until midnight, dry tomorrow"),
    ],
)
def test_no_rain_stops_time_unless_it_is_wet_now_and_dry_later_today(
    current_code: int, today: list[int]
) -> None:
    # Given conditions now, and today's hours, with every hour tomorrow dry
    upstream = Upstream()
    upstream.weather = forecast(
        current={"weather_code": current_code},
        hourly={"weather_code": today + [3] * 144},
    )
    clock = SettableClock(datetime.datetime(2026, 12, 14, 17, 5, tzinfo=LONDON))
    with running_feed(upstream, clock) as get:
        # When Terminus GETs /dashboard.json
        weather = get()["weather"]

    # Then there is no time for the rain to stop
    assert weather["rain_stops_at"] is None


def test_a_stale_forecast_leaves_out_the_rain_stop_already_past() -> None:
    # Given a forecast fetched at 08:00, raining until 12:00, and Open-Meteo
    # failing every fetch after it
    upstream = Upstream()
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        get()
        upstream.weather = fails

        # When Terminus GETs /dashboard.json at 12:30
        clock.moment = datetime.datetime(2026, 12, 14, 12, 30, tzinfo=LONDON)
        weather = get()["weather"]

    # Then the stale forecast says nothing of the rain stopping, since 12:00 has passed
    assert weather["stale"] is True
    assert weather["rain_stops_at"] is None


def test_a_forecast_kept_past_midnight_starts_its_days_with_today() -> None:
    # Given a forecast fetched on the 14th at 08:00, and Open-Meteo failing every
    # fetch after it
    upstream = Upstream()
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        fetched_days = [day["date"] for day in get()["weather"]["days"]]
        upstream.weather = fails

        # When Terminus GETs /dashboard.json just after midnight
        clock.moment = datetime.datetime(2026, 12, 15, 0, 5, tzinfo=LONDON)
        weather = get()["weather"]

    # Then the 14th is left out, so the first day is today and the screen's Today
    # and Upcoming hold no day that has passed
    assert fetched_days[0] == "2026-12-14"
    assert [day["date"] for day in weather["days"]] == fetched_days[1:]


def test_the_header_shows_todays_highest_uv_index() -> None:
    # Given highest UV indexes of 3.4 today and 4.5 tomorrow, in British Summer Time,
    # and Open-Meteo failing every fetch after the first
    upstream = Upstream()
    upstream.weather = forecast(
        daily={
            "time": [f"2026-07-{day}" for day in range(14, 21)],
            "uv_index_max": [3.4, 4.5, 0, 0, 0, 0, 0],
        }
    )
    clock = SettableClock(datetime.datetime(2026, 7, 14, 8, 0, tzinfo=LONDON))
    with running_feed(upstream, clock) as get:
        # When Terminus GETs /dashboard.json today, and again just after midnight,
        # while it is still today in UTC
        today = get()
        upstream.weather = fails
        clock.moment = datetime.datetime(2026, 7, 15, 0, 5, tzinfo=LONDON)
        tomorrow = get()

    # Then each day has its own UV index, in whole numbers with a half rounded up, and
    # the header shows it
    assert (today["weather"]["uv_index"], tomorrow["weather"]["uv_index"]) == (3, 5)
    assert "UV 3" in screen_text(render(today))


def test_a_day_with_no_uv_index_reported_shows_none_beside_its_forecast() -> None:
    # Given a forecast with no highest UV index for today
    upstream = Upstream()
    upstream.weather = forecast(daily={"uv_index_max": [None, 1, 1, 1, 1, 1, 1]})
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When Terminus GETs /dashboard.json
        document = get()

    # Then the forecast shows without a UV index
    weather = document["weather"]
    assert (weather["status"], weather["uv_index"]) == ("available", None)
    assert "UV" not in screen_text(render(document))


@pytest.mark.parametrize(
    ("aqi", "band"),
    [
        (20, "Good"),
        (21, "Fair"),
        (40, "Fair"),
        (45, "Moderate"),
        (60, "Moderate"),
        (61, "Poor"),
        (80, "Poor"),
        (81, "Very poor"),
        (100, "Very poor"),
        (101, "Extremely poor"),
    ],
)
def test_the_header_shows_the_air_quality_band(aqi: int, band: str) -> None:
    # Given Open-Meteo reporting a European AQI
    upstream = Upstream()
    upstream.air = air(european_aqi=aqi)
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When Terminus GETs /dashboard.json
        document = get()

    # Then the air quality is its band, the better one where two meet, and the header
    # shows it
    assert document["weather"]["air_quality"] == band
    assert f"Air {band}" in screen_text(render(document))


def test_pollen_still_shows_when_no_air_quality_index_is_reported() -> None:
    # Given an air-quality answer with pollen but no European AQI
    upstream = Upstream()
    upstream.air = air(european_aqi=None, grass_pollen=60.0)
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When Terminus GETs /dashboard.json
        weather = get()["weather"]

    # Then only the air quality is missing
    assert weather["air_quality"] is None
    assert weather["pollen"] == {"type": "grass", "level": "High"}


@pytest.mark.parametrize("measure", ["european_aqi", "grass_pollen"])
def test_an_impossible_air_reading_is_not_shown_as_good_air(measure: str) -> None:
    # Given an air-quality answer with a reading below zero
    upstream = Upstream()
    upstream.air = air(**{measure: -1})
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When Terminus GETs /dashboard.json
        weather = get()["weather"]

    # Then the answer is not trusted: neither air quality nor pollen shows
    assert (weather["air_quality"], weather["pollen"]) == (None, None)


def test_the_header_names_the_pollen_type_at_the_highest_level() -> None:
    # Given 60 grains of grass pollen, a High level, and 70 of birch, only Moderate
    upstream = Upstream()
    upstream.air = air(grass_pollen=60.0, birch_pollen=70.0)
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When Terminus GETs /dashboard.json
        document = get()

    # Then the pollen is grass at High, and the header shows it
    assert document["weather"]["pollen"] == {"type": "grass", "level": "High"}
    assert "Pollen High (grass)" in screen_text(render(document))


def test_of_two_pollen_types_at_the_same_level_the_one_with_more_grains_is_named() -> (
    None
):
    # Given 90.1 grains of grass pollen and 90.4 of birch, both at a High level
    upstream = Upstream()
    upstream.air = air(grass_pollen=90.1, birch_pollen=90.4)
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When Terminus GETs /dashboard.json
        weather = get()["weather"]

    # Then the pollen is birch
    assert weather["pollen"] == {"type": "birch", "level": "High"}


@pytest.mark.parametrize(
    ("kind", "moderate", "high", "very_high"),
    [
        ("grass", 30, 50, 150),
        ("birch", 40, 80, 200),
        ("alder", 11, 70, 250),
        ("olive", 11, 70, 250),
        ("mugwort", 6, 15, 50),
        ("ragweed", 6, 11, 40),
    ],
)
def test_each_pollen_type_has_its_own_levels(
    kind: str, moderate: int, high: int, very_high: int
) -> None:
    # Given one pollen type in the air, from 1 grain up to and past each level's start
    upstream = Upstream()
    clock = SettableClock(EIGHT_AM)
    levels = {}
    with running_feed(upstream, clock) as get:
        for grains in (
            1, moderate - 1, moderate, high - 1, high, very_high - 1, very_high,
        ):  # fmt: skip
            upstream.air = air(**{f"{kind}_pollen": float(grains)})
            # When Terminus GETs /dashboard.json after each fetch
            levels[grains] = get()["weather"]["pollen"]
            clock.advance(600)

    # Then the level rises exactly where that type's next one starts
    assert levels == {
        grains: {"type": kind, "level": level}
        for grains, level in (
            (1, "Low"),
            (moderate - 1, "Low"),
            (moderate, "Moderate"),
            (high - 1, "Moderate"),
            (high, "High"),
            (very_high - 1, "High"),
            (very_high, "Very high"),
        )
    }


@pytest.mark.parametrize(
    "grains",
    [
        pytest.param(0.0, id="none"),
        pytest.param(None, id="not reported"),
        pytest.param(0.4, id="rounds to none"),
    ],
)
def test_no_pollen_is_shown_out_of_season(grains: float | None) -> None:
    # Given every pollen type at zero, absent or under half a grain
    upstream = Upstream()
    kinds = ("alder", "birch", "grass", "mugwort", "olive", "ragweed")
    upstream.air = air(**{f"{kind}_pollen": grains for kind in kinds})
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When Terminus GETs /dashboard.json
        document = get()

    # Then there is no pollen, and the header still shows the UV and air quality
    assert document["weather"]["pollen"] is None
    text = screen_text(render(document))
    assert "UV 1 · Air Fair" in text
    assert "Pollen" not in text


def test_a_failed_air_quality_call_leaves_the_forecast_and_uv_showing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Given air quality and pollen fetched at 08:00
    upstream = Upstream()
    upstream.air = air(grass_pollen=60.0)
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        first = get()["weather"]

        # When only the air-quality call fails at the next fetch, at 08:10
        upstream.air = fails
        clock.advance(600)
        document = get()

    # Then air quality and pollen are gone rather than old, and the rest is fresh
    assert first["pollen"] is not None
    assert document["weather"] == {
        **first,
        "fetched_at": "2026-12-14T08:10:00+00:00",
        "air_quality": None,
        "pollen": None,
    }
    text = screen_text(render(document))
    assert "UV 1" in text
    assert "Air" not in text
    # And the log says why, without the request's URL, which holds the home location
    assert "Air quality and pollen unavailable: HTTPStatusError 503" in caplog.messages


def test_an_air_quality_answer_without_readings_leaves_the_forecast_showing() -> None:
    # Given Open-Meteo's air quality answering with no current readings
    upstream = Upstream()
    upstream.air = lambda _: httpx.Response(200, json={})
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When Terminus GETs /dashboard.json
        weather = get()["weather"]

    # Then only air quality and pollen are missing
    assert weather["status"] == "available"
    assert (weather["air_quality"], weather["pollen"]) == (None, None)


def test_an_air_quality_reply_that_never_finishes_leaves_the_forecast_showing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given an air-quality reply that never completes, and a short deadline
    monkeypatch.setattr("dashboard_feed.weather.OPEN_METEO_DEADLINE_SECONDS", 0.5)
    upstream = Upstream()

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "air-quality-api.open-meteo.com":
            await asyncio.sleep(3600)
        return upstream.handle(request)

    # When Terminus GETs /dashboard.json
    with Feed(
        settings(), SettableClock(EIGHT_AM), httpx.MockTransport(handler)
    ) as feed:
        document = json.loads(feed.get("/dashboard.json").body)

    # Then only air quality and pollen are missing
    weather = document["weather"]
    assert weather["status"] == "available"
    assert (weather["air_quality"], weather["pollen"]) == (None, None)


def test_air_quality_and_pollen_show_when_the_forecast_fails() -> None:
    # Given Open-Meteo's forecast failing and its air quality answering
    upstream = Upstream()
    upstream.weather = fails
    upstream.air = air(grass_pollen=60.0)
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When Terminus GETs /dashboard.json
        document = get()

    # Then the header shows both beside the unavailable forecast
    assert document["weather"]["status"] == "unavailable"
    assert "Air Fair · Pollen High (grass)" in screen_text(render(document))


def test_open_meteo_is_told_the_home_location_to_two_decimals_only() -> None:
    # Given postcodes.io placing the postcode at 52.345678, -1.234567
    upstream = Upstream()
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When the feed fetches the forecast
        get()

    # Then both its calls ask for those coordinates rounded to 2 decimals
    requests = upstream.weather_requests + upstream.air_requests
    assert len(requests) == 2
    for request in requests:
        params = request.url.params
        assert (params["latitude"], params["longitude"]) == ("52.35", "-1.23")


def test_the_postcode_is_looked_up_once_and_kept() -> None:
    # Given a successful postcode lookup at 08:00
    upstream = Upstream()
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        get()

        # When the weather refreshes again 10 minutes later
        clock.advance(600)
        get()

    # Then the forecast was fetched again but postcodes.io was not called again
    assert len(upstream.weather_requests) == 2
    assert len(upstream.postcode_requests) == 1


def test_a_postcodes_io_outage_leaves_weather_unavailable_and_buses_intact(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Given postcodes.io failing with 503
    upstream = Upstream()
    upstream.postcode = fails
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When Terminus GETs /dashboard.json
        document = get()

    # Then weather is unavailable and the bus stop still shows its arrivals
    assert document["weather"]["status"] == "unavailable"
    assert upstream.weather_requests == []
    (bus,) = document["buses"]
    assert bus["status"] == "available"
    # And the log names the status but never the postcode
    assert "503" in caplog.text
    assert_postcode_not_in(caplog.text)


def not_found(_: httpx.Request) -> httpx.Response:
    return httpx.Response(404, json={"status": 404, "error": "Postcode not found"})


def test_an_unknown_postcode_leaves_weather_unavailable_and_says_so(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Given postcodes.io answering 404
    upstream = Upstream()
    upstream.postcode = not_found
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When the weather refreshes
        weather = get()["weather"]

    # Then weather is unavailable and the log says the postcode was not found,
    # without quoting it
    assert weather["status"] == "unavailable"
    assert "postcode not found" in caplog.text
    assert_postcode_not_in(caplog.text)


def test_weather_becomes_available_once_postcodes_io_answers_again() -> None:
    # Given a failed lookup at 08:00
    upstream = Upstream()
    upstream.postcode = fails
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        get()

        # When the next weather refresh is due 10 minutes later and postcodes.io answers
        upstream.postcode = located
        clock.advance(600)
        weather = get()["weather"]

    # Then weather becomes available
    assert weather["status"] == "available"
    assert len(upstream.postcode_requests) == 2


def test_a_failing_postcodes_io_is_called_once_every_ten_minutes() -> None:
    # Given postcodes.io that keeps failing
    upstream = Upstream()
    upstream.postcode = fails
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        # When Terminus GETs /dashboard.json repeatedly within 10 minutes
        for _ in range(5):
            get()
            clock.advance(110)

    # Then postcodes.io was called once
    assert len(upstream.postcode_requests) == 1


def test_neither_postcodes_io_nor_open_meteo_is_called_in_the_quiet_window() -> None:
    # Given the quiet window
    upstream = Upstream()
    clock = SettableClock(datetime.datetime(2026, 12, 14, 3, 0, tzinfo=LONDON))
    with running_feed(upstream, clock) as get:
        # When Terminus GETs /dashboard.json
        get()

    # Then neither postcodes.io nor Open-Meteo is called
    assert upstream.postcode_requests == []
    assert upstream.weather_requests == []


def test_open_meteo_is_not_called_when_the_quiet_window_starts_during_the_lookup() -> (
    None
):
    # Given a postcode lookup at 00:29 that takes until 00:31, past the 00:30 sleep start
    upstream = Upstream()
    clock = SettableClock(datetime.datetime(2026, 12, 14, 0, 29, tzinfo=LONDON))

    def slow(request: httpx.Request) -> httpx.Response:
        clock.advance(120)
        return located(request)

    upstream.postcode = slow
    with running_feed(upstream, clock) as get:
        # When Terminus GETs /dashboard.json at 00:29
        get()
        calls_asleep = upstream.weather_requests + upstream.air_requests

        # And again once the feed is awake
        clock.moment = datetime.datetime(2026, 12, 14, 6, 20, tzinfo=LONDON)
        weather = get()["weather"]

    # Then neither forecast nor air quality is asked for until the feed is awake
    assert calls_asleep == []
    assert (weather["status"], weather["air_quality"]) == ("available", "Fair")


def test_a_postcode_written_in_lower_case_without_a_space_is_looked_up_normally() -> (
    None
):
    # Given a postcode written in lower case without a space
    upstream = Upstream()
    config = settings(postcode="zz11zz")
    with running_feed(upstream, SettableClock(EIGHT_AM), config) as get:
        # When the feed starts and looks it up
        get()

    # Then it loads and looks up the postcode in upper case with one space
    assert config.weather.postcode == "ZZ1 1ZZ"
    (lookup,) = upstream.postcode_requests
    assert lookup.url.path == "/postcodes/ZZ1 1ZZ"


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(
            {"status": 200, "result": {"latitude": None, "longitude": None}},
            id="a postcode with no coordinates",
        ),
        pytest.param({"status": 200}, id="no result"),
    ],
)
def test_a_lookup_without_coordinates_leaves_weather_unavailable_and_is_retried(
    body: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    # Given postcodes.io answering 200 without usable coordinates
    upstream = Upstream()
    upstream.postcode = lambda _: httpx.Response(200, json=body)
    clock = SettableClock(EIGHT_AM)
    with running_feed(upstream, clock) as get:
        # When the weather refreshes, and again 10 minutes later
        first = get()["weather"]
        clock.advance(600)
        get()

    # Then weather is unavailable, Open-Meteo is not asked, the log blames the
    # lookup without the postcode, and the lookup is tried again
    assert first["status"] == "unavailable"
    assert upstream.weather_requests == []
    assert "Postcode lookup failed" in caplog.text
    assert_postcode_not_in(caplog.text)
    assert len(upstream.postcode_requests) == 2


def test_a_postcodes_io_that_never_finishes_replying_leaves_buses_intact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given postcodes.io whose reply never completes, and a short lookup deadline
    monkeypatch.setattr(postcode, "POSTCODE_DEADLINE_SECONDS", 1)
    upstream = Upstream()

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.postcodes.io":
            await asyncio.sleep(3600)
        return upstream.handle(request)

    # When Terminus GETs /dashboard.json
    with Feed(
        settings(), SettableClock(EIGHT_AM), httpx.MockTransport(handler)
    ) as feed:
        document = json.loads(feed.get("/dashboard.json").body)

    # Then weather is unavailable and the bus stop still shows its arrivals
    assert document["weather"]["status"] == "unavailable"
    (bus,) = document["buses"]
    assert bus["status"] == "available"


def test_the_postcode_never_reaches_the_logs_even_at_info(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Given every logger recording at INFO
    caplog.set_level(logging.INFO)
    upstream = Upstream()
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When the feed looks the postcode up and fetches the forecast
        get()

    # Then the forecast and bus calls are logged, but not the postcodes.io request
    assert "api.open-meteo.com" in caplog.text
    assert "api.tfl.gov.uk" in caplog.text
    assert "api.postcodes.io" not in caplog.text
    assert_postcode_not_in(caplog.text)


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


WMO_CONDITIONS = [
    (0, "Clear"),
    (1, "Mostly clear"),
    (2, "Partly cloudy"),
    (3, "Cloudy"),
    (45, "Fog"),
    (48, "Freezing fog"),
    (51, "Light drizzle"),
    (53, "Drizzle"),
    (55, "Heavy drizzle"),
    (56, "Icy drizzle"),
    (57, "Icy drizzle"),
    (61, "Light rain"),
    (63, "Rain"),
    (65, "Heavy rain"),
    (66, "Freezing rain"),
    (67, "Freezing rain"),
    (71, "Light snow"),
    (73, "Snow"),
    (75, "Heavy snow"),
    (77, "Snow grains"),
    (80, "Light showers"),
    (81, "Showers"),
    (82, "Heavy showers"),
    (85, "Snow showers"),
    (86, "Snow showers"),
    (95, "Thunder"),
    (96, "Thunder, hail"),
    (99, "Thunder, hail"),
]


@pytest.mark.parametrize(("code", "words"), WMO_CONDITIONS)
def test_each_wmo_weather_code_is_worded_as_its_conditions(
    code: int, words: str
) -> None:
    # Given Open-Meteo forecasting the WMO code for now, today and every hour
    upstream = Upstream()
    upstream.weather = forecast(
        current={"weather_code": code},
        daily={"weather_code": [code] * 7},
        hourly={"weather_code": [code] * 168},
    )
    with running_feed(upstream, SettableClock(EIGHT_AM), settings(days=1)) as get:
        # When Terminus GETs /dashboard.json
        weather = get()["weather"]

    # Then now, today and the part of the day now are all worded as the code's
    # conditions
    assert (
        weather["current"]["conditions"],
        weather["days"][0]["conditions"],
        weather["parts"][0]["conditions"],
    ) == (words, words, words)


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
        calls_in_the_first_ten_minutes = (
            len(upstream.weather_requests),
            len(upstream.air_requests),
        )
        document = get()

    # Then one forecast and one air quality served the first ten minutes, and 08:10
    # fetched the next
    assert calls_in_the_first_ten_minutes == (1, 1)
    assert len(upstream.weather_requests) == 2
    assert len(upstream.air_requests) == 2
    assert document["weather"]["fetched_at"] == "2026-12-14T08:10:00+00:00"


def test_the_ten_minutes_run_from_the_calls_not_from_a_slow_postcode_lookup() -> None:
    # Given a first request at 08:00:00 whose postcode lookup takes 14 s
    upstream = Upstream()
    clock = SettableClock(EIGHT_AM)

    def slow(request: httpx.Request) -> httpx.Response:
        clock.advance(14)
        return located(request)

    upstream.postcode = slow
    with running_feed(upstream, clock) as get:
        get()

        # When Terminus GETs /dashboard.json at 08:10:00, then at 08:10:14
        clock.advance(586)
        get()
        calls_at_ten_past = (len(upstream.weather_requests), len(upstream.air_requests))
        clock.advance(14)
        get()

    # Then the forecast and air quality are only fetched again at 08:10:14
    assert calls_at_ten_past == (1, 1)
    assert (len(upstream.weather_requests), len(upstream.air_requests)) == (2, 2)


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
    upstream.weather = upstream.air = fails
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
        "parts": [],
        "rain_stops_at": None,
        "uv_index": None,
        "air_quality": None,
        "pollen": None,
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
        pytest.param("uv_index_max", [-1] * 7, id="UV under 0"),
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


def test_a_forecast_without_hourly_data_is_unavailable() -> None:
    # Given Open-Meteo answering with no hourly block
    recorded = json.loads((FIXTURES / "open-meteo/forecast.json").read_text())
    del recorded["hourly"]
    upstream = Upstream()
    upstream.weather = lambda _: httpx.Response(200, json=recorded)
    with running_feed(upstream, SettableClock(EIGHT_AM)) as get:
        # When Terminus GETs /dashboard.json
        weather = get()["weather"]

    # Then weather is unavailable, with no parts of the day and no time for the rain
    # to stop
    assert (weather["status"], weather["parts"], weather["rain_stops_at"]) == (
        "unavailable",
        [],
        None,
    )


def october_clock_change(codes: list[int]) -> Reply:
    """Open-Meteo's hours for 25 October 2026, listing 01:00 twice, once in BST
    and once in GMT, with each slot's weather code from codes, then dry."""
    local_times = ["2026-10-25T00:00", "2026-10-25T01:00", "2026-10-25T01:00"]
    local_times += [f"2026-10-25T{hour:02d}:00" for hour in range(2, 24)]
    local_times += [f"2026-10-26T{hour:02d}:00" for hour in range(24)]
    local_times += ["2026-10-27T00:00"] * (168 - len(local_times))
    return forecast(
        current={"weather_code": codes[0]},
        hourly={
            "time": local_times,
            "temperature_2m": [5.0] * 168,
            "precipitation_probability": [10] * 168,
            "weather_code": codes + [3] * (168 - len(codes)),
        },
    )


@contextmanager
def awake_through_the_repeated_hour(upstream: Upstream) -> Iterator[Get]:
    """A feed awake through the repeated 01:00-02:00 hour, at 01:30 BST."""
    clock = SettableClock(datetime.datetime(2026, 10, 25, 0, 30, tzinfo=datetime.UTC))
    with running_feed(
        upstream, clock, settings(sleep_start="02:30", sleep_end="07:00")
    ) as get:
        yield get


def test_the_overnight_through_the_repeated_october_hour_counts_only_its_second_pass() -> (
    None
):
    # Given 01:00 listed twice on 25 October, the BST pass at 20° with thunder and
    # the GMT pass at 9° and cloudy, every other hour 5° and cloudy
    local_times = ["2026-10-25T00:00", "2026-10-25T01:00", "2026-10-25T01:00"]
    local_times += [f"2026-10-25T{hour:02d}:00" for hour in range(2, 24)]
    local_times += ["2026-10-26T00:00"] * (168 - len(local_times))
    upstream = Upstream()
    upstream.weather = forecast(
        current={"weather_code": 3},
        hourly={
            "time": local_times,
            "temperature_2m": [5.0, 20.0, 9.0] + [5.0] * 165,
            "precipitation_probability": [10] * 168,
            "weather_code": [3, 95, 3] + [3] * 165,
        },
    )
    # And the feed rendering at 01:30 GMT, after the BST pass is over
    clock = SettableClock(datetime.datetime(2026, 10, 25, 1, 30, tzinfo=datetime.UTC))
    with running_feed(upstream, clock, awake_all_night()) as get:
        # When Terminus GETs /dashboard.json
        weather = get()["weather"]

    # Then the Overnight counts the GMT pass, not the BST pass already over, and
    # ends at 06:00 GMT
    (overnight,) = weather["parts"]
    assert (
        overnight["start"],
        overnight["end"],
        overnight["high_c"],
        overnight["conditions"],
    ) == ("2026-10-25T00:00:00+01:00", "2026-10-25T06:00:00+00:00", 9, "Cloudy")


def test_rain_stopping_in_the_repeated_october_hour_says_so() -> None:
    # Given rain at 00:00 and 01:00 BST, dry from 01:00 GMT, the repeated hour
    upstream = Upstream()
    upstream.weather = october_clock_change([61, 61, 3])
    with awake_through_the_repeated_hour(upstream) as get:
        # When Terminus GETs /dashboard.json at 01:30 BST, the first pass
        weather = get()["weather"]

    # Then the rain is expected to stop at 01:00 GMT, not 02:00
    assert weather["rain_stops_at"] == "2026-10-25T01:00:00+00:00"
