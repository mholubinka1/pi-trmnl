"""Bin day: the bin reminder's next collection, as the header shows it."""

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
from conftest import fixture, screen_text
from screen import render

from dashboard_feed import bins
from dashboard_feed.config import Settings
from dashboard_feed.feed import Feed

FIXTURES = Path(__file__).parent / "fixtures"
SCHEMA = json.loads(
    (Path(__file__).parents[1] / "schema" / "dashboard.schema.json").read_text()
)
LONDON = ZoneInfo("Europe/London")
MONDAY = datetime.datetime(2026, 12, 14, 8, 0, tzinfo=LONDON)
BINS_URL = "http://bins.test:8090/collections.json"
FORECAST = {
    "api.postcodes.io": (FIXTURES / "postcodes-io/ZZ1-1ZZ.json").read_bytes(),
    "api.open-meteo.com": (FIXTURES / "open-meteo/forecast.json").read_bytes(),
}

Reply = Callable[[httpx.Request], httpx.Response]


class SettableClock:
    """A clock that stays where it is put."""

    def __init__(self, moment: datetime.datetime) -> None:
        self.moment = moment

    def now(self) -> datetime.datetime:
        return self.moment

    def advance(self, **by: float) -> None:
        self.moment += datetime.timedelta(**by)


def collection(date: str, *bins: str) -> Reply:
    """The bin reminder's answer when bins are next collected on date."""
    return lambda _: httpx.Response(
        200,
        json={
            "fetched_at": "2026-12-13T18:00:43+00:00",
            "next": {"date": date, "bins": list(bins)},
        },
    )


def unreachable(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("refused", request=request)


class BinReminder:
    """The bin reminder as the feed sees it. Of the rest, only the forecast answers."""

    def __init__(self, reply: Reply) -> None:
        self.reply = reply
        self.calls = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.host in FORECAST:
            return httpx.Response(200, content=FORECAST[request.url.host])
        if str(request.url) != BINS_URL:
            return httpx.Response(404)
        self.calls += 1
        return self.reply(request)


Get = Callable[[], dict[str, Any]]


@contextmanager
def running_feed(
    reminder: BinReminder, clock: SettableClock, configured: bool = True
) -> Iterator[Get]:
    """A started feed; yields a function that GETs /dashboard.json from it."""
    settings = Settings.model_validate(
        {
            "tfl": {"app_key": "test-tfl-key"},
            "rail": {"api_key": "test-rail-key"},
            "schedule": {
                "sleep_start": "00:30",
                "sleep_end": "06:30",
                "refresh_seconds": 60,
            },
            "weather": {"postcode": "ZZ1 1ZZ", "days": 7},
            "boards": [],
            "bus_stops": [],
            **({"bins": {"url": BINS_URL}} if configured else {}),
        }
    )
    with Feed(settings, clock, httpx.MockTransport(reminder.handle)) as feed:

        def get() -> dict[str, Any]:
            response = feed.get("/dashboard.json")
            assert response.status == 200
            document: dict[str, Any] = json.loads(response.body)
            jsonschema.validate(document, SCHEMA)
            return document

        yield get


def test_the_header_shows_the_next_bin_day() -> None:
    # Given the bin reminder answers with Thursday's collection of two bins
    reminder = BinReminder(
        collection(
            "2026-12-17", "Mixed Recycling (Cans, Plastics & Glass)", "Food Waste"
        )
    )

    # When the screen is rendered on the Monday before
    with running_feed(reminder, SettableClock(MONDAY)) as get:
        text = screen_text(render(get()))

    # Then the header shows the day and both bins by their short names
    assert "Waste Collections: Thu 17 Dec – Recycling, Food" in text


@pytest.fixture
def london_renderer(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Render as a process in London does: its days are not all 24 hours long."""
    with monkeypatch.context() as patch:
        patch.setenv("TZ", "Europe/London")
        time.tzset()
        yield
    time.tzset()


@pytest.mark.usefixtures("london_renderer")
@pytest.mark.parametrize(
    ("now", "date", "shown"),
    [
        ("2026-12-22T00:05:00+00:00", "2026-12-22", "Today"),
        ("2026-12-22T23:55:00+00:00", "2026-12-23", "Tomorrow"),
        ("2026-12-22T23:55:00+00:00", "2026-12-24", "Thu 24 Dec"),
        ("2026-12-22T00:05:00+00:00", "2026-12-29", "Tue 29 Dec"),
        # The clocks change in between: days of 25 hours, then of 23.
        ("2026-10-25T00:05:00+01:00", "2026-10-26", "Tomorrow"),
        ("2026-10-24T00:05:00+01:00", "2026-10-26", "Mon 26 Oct"),
        ("2027-03-28T00:05:00+00:00", "2027-03-29", "Tomorrow"),
        ("2027-03-27T00:05:00+00:00", "2027-03-29", "Mon 29 Mar"),
    ],
)
def test_a_bin_day_is_named_today_or_tomorrow_and_otherwise_dated(
    now: str, date: str, shown: str
) -> None:
    # Given a next bin day some days from now
    document = fixture("normal")
    document["generated_at"] = now
    document["bins"] = {"date": date, "bins": ["Food"]}

    # When the screen is rendered
    text = screen_text(render(document))

    # Then today and tomorrow are named, and any later day has its weekday and date
    assert f"Waste Collections: {shown} – Food" in text


def test_there_is_no_bin_day_until_the_bin_reminder_answers() -> None:
    # Given a bin reminder that has never answered
    reminder = BinReminder(unreachable)

    # When the dashboard is requested and the screen rendered
    with running_feed(reminder, SettableClock(MONDAY)) as get:
        document = get()

    # Then no bin day is shown
    assert document["bins"] is None
    assert "Waste Collections" not in screen_text(render(document))


def test_without_a_bins_block_the_bin_reminder_is_never_called(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Given a config with no bins block
    reminder = BinReminder(collection("2026-12-17", "Food Waste"))

    # When the dashboard is requested
    with running_feed(reminder, SettableClock(MONDAY), configured=False) as get:
        document = get()

    # Then no call is made or reported as failed, and there is no bin day
    assert reminder.calls == 0
    assert "Bin reminder" not in caplog.text
    assert document["bins"] is None


def test_the_bin_reminder_is_asked_once_an_hour() -> None:
    # Given a dashboard already requested once
    reminder = BinReminder(collection("2026-12-17", "Food Waste"))
    clock = SettableClock(MONDAY)
    with running_feed(reminder, clock) as get:
        get()

        # When it is requested again within the hour, and then once the hour is up
        clock.advance(minutes=59)
        within_the_hour = get()
        calls_within_the_hour = reminder.calls
        clock.advance(minutes=1)
        get()

    # Then the first answer served the whole hour
    assert within_the_hour["bins"] == {"date": "2026-12-17", "bins": ["Food"]}
    assert calls_within_the_hour == 1
    assert reminder.calls == 2


def test_a_failed_call_is_tried_again_after_10_minutes() -> None:
    # Given a bin reminder that has just restarted, so it has no answer yet
    reminder = BinReminder(lambda _: httpx.Response(503))
    clock = SettableClock(MONDAY)
    with running_feed(reminder, clock) as get:
        get()
        reminder.reply = collection("2026-12-17", "Food Waste")

        # When the dashboard is requested 9 minutes later, and then after 10
        clock.advance(minutes=9)
        too_soon = get()
        clock.advance(minutes=1)
        retried = get()

        # Then bin day is back after 10 minutes, not an hour
        assert too_soon["bins"] is None
        assert retried["bins"] == {"date": "2026-12-17", "bins": ["Food"]}

        # And the calls are an hour apart again
        clock.advance(minutes=59)
        get()
        assert reminder.calls == 2


def test_bin_day_outlives_failures_until_its_date_passes() -> None:
    # Given Thursday's bin day, from a bin reminder that then cannot be reached
    reminder = BinReminder(collection("2026-12-17", "Food Waste"))
    clock = SettableClock(MONDAY)
    with running_feed(reminder, clock) as get:
        get()
        reminder.reply = unreachable

        # When the dashboard is requested late on Thursday, and just after midnight
        clock.moment = datetime.datetime(2026, 12, 17, 23, 59, tzinfo=LONDON)
        on_the_day = get()
        clock.advance(minutes=1)
        the_day_after = get()

    # Then bin day lasts to the end of its date, and is then dropped
    assert reminder.calls > 1
    assert on_the_day["bins"] == {"date": "2026-12-17", "bins": ["Food"]}
    assert the_day_after["bins"] is None


def test_bin_day_is_dropped_at_local_midnight_in_summer() -> None:
    # Given a bin day on Thursday 16 July, when local time is an hour ahead of UTC
    reminder = BinReminder(collection("2026-07-16", "Food Waste"))
    clock = SettableClock(datetime.datetime(2026, 7, 16, 23, 50, tzinfo=LONDON))
    with running_feed(reminder, clock) as get:
        on_the_day = get()

        # When it is Friday in London and still Thursday in UTC
        clock.advance(minutes=20)
        the_day_after = get()

    # Then Thursday's bin day is no longer shown
    assert on_the_day["bins"] == {"date": "2026-07-16", "bins": ["Food"]}
    assert the_day_after["bins"] is None


def test_no_next_collection_clears_the_bin_day() -> None:
    # Given a bin day already shown
    reminder = BinReminder(collection("2026-12-17", "Food Waste"))
    clock = SettableClock(MONDAY)
    with running_feed(reminder, clock) as get:
        get()

        # When the bin reminder next answers that no collection is coming
        reminder.reply = lambda _: httpx.Response(
            200, json={"fetched_at": "2026-12-14T08:30:00+00:00", "next": None}
        )
        clock.advance(hours=1)
        document = get()

        # Then no bin day is shown, and that answer too lasts an hour
        clock.advance(minutes=59)
        get()
    assert document["bins"] is None
    assert reminder.calls == 2


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(503),
        httpx.Response(503, json={"next": {"date": "2026-12-18", "bins": ["Food"]}}),
        httpx.Response(200, text="<html>Sign in</html>"),
        httpx.Response(200, json={"fetched_at": "2026-12-14T08:30:00+00:00"}),
        httpx.Response(200, json={"next": {"date": "Thursday", "bins": ["Food"]}}),
        httpx.Response(200, json={"next": {"date": "2026-12-18", "bins": []}}),
        httpx.Response(200, json={"next": {"date": "2026-12-18", "bins": "Food"}}),
        httpx.Response(200, json={"next": {"date": "2026-12-18", "bins": [" "]}}),
    ],
    ids=[
        "503",
        "503 with a collection",
        "not JSON",
        "no next",
        "bad date",
        "no bins",
        "bins not a list",
        "blank",
    ],
)
def test_an_answer_that_cannot_be_read_keeps_the_last_bin_day(
    answer: httpx.Response,
) -> None:
    # Given a bin day already shown
    reminder = BinReminder(collection("2026-12-17", "Food Waste"))
    clock = SettableClock(MONDAY)
    with running_feed(reminder, clock) as get:
        get()

        # When the bin reminder next answers with something unreadable
        reminder.reply = lambda _: answer
        clock.advance(hours=1)
        document = get()

    # Then the last good bin day is still shown
    assert reminder.calls == 2
    assert document["bins"] == {"date": "2026-12-17", "bins": ["Food"]}


def test_the_bin_reminder_is_not_called_in_the_quiet_window() -> None:
    # Given a bin day fetched before the screen went to sleep on Wednesday night
    reminder = BinReminder(collection("2026-12-17", "Food Waste"))
    clock = SettableClock(datetime.datetime(2026, 12, 16, 23, 0, tzinfo=LONDON))
    with running_feed(reminder, clock) as get:
        get()

        # When the dashboard is requested in the quiet window, once an hour is up
        clock.advance(hours=3)
        asleep = get()

    # Then no call is made, and the bin day known is still served
    assert asleep["asleep"]
    assert reminder.calls == 1
    assert asleep["bins"] == {"date": "2026-12-17", "bins": ["Food"]}


def test_a_name_the_table_does_not_know_is_given_in_full() -> None:
    # Given a collection of every bin the council has, and one it has just added
    reminder = BinReminder(
        collection(
            "2026-12-17",
            "Mixed Recycling (Cans, Plastics & Glass)",
            "Paper & Cardboard",
            "Non-Recyclable Refuse",
            "Food Waste",
            "Garden Waste",
            "Small Electricals (Bagged)",
        )
    )

    # When the dashboard is requested
    with running_feed(reminder, SettableClock(MONDAY)) as get:
        document = get()

    # Then the known ones are shortened and the new one keeps its whole name
    assert document["bins"]["bins"] == [
        "Recycling",
        "Paper",
        "Refuse",
        "Food",
        "Garden",
        "Small Electricals (Bagged)",
    ]


def test_bin_day_shows_when_the_air_beside_it_is_unknown() -> None:
    # Given a bin day, with no UV index, air quality or pollen to share its line
    document = fixture("normal")
    document["weather"].update(uv_index=None, air_quality=None, pollen=None)

    # When the screen is rendered
    text = screen_text(render(document))

    # Then bin day is still shown
    assert "Waste Collections: Tue 15 Dec – Recycling, Food" in text


def test_a_bin_name_is_shown_as_written_not_as_markup() -> None:
    # Given a new bin whose name holds characters that mean something in HTML
    document = fixture("normal")
    document["bins"]["bins"] = ["Glass <Jars> & Tins"]

    # When the screen is rendered
    text = screen_text(render(document))

    # Then the whole name shows
    assert "Waste Collections: Tue 15 Dec – Glass <Jars> & Tins" in text


async def never(_: httpx.Request) -> httpx.Response:
    await asyncio.sleep(3600)
    raise AssertionError("unreachable")


def test_a_bin_reminder_that_never_finishes_does_not_hold_up_the_rest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given a bin reminder whose answer never completes, and a short deadline
    monkeypatch.setattr(bins, "DEADLINE_SECONDS", 0.1)
    reminder = BinReminder(never)  # type: ignore[arg-type]

    # When Terminus GETs /dashboard.json
    with running_feed(reminder, SettableClock(MONDAY)) as get:
        started = time.monotonic()
        document = get()
        took = time.monotonic() - started

    # Then it is answered soon, with the weather and no bin day
    assert took < 5
    assert document["weather"]["status"] == "available"
    assert document["bins"] is None
