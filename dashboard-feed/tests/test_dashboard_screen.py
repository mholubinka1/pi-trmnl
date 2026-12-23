"""The dashboard screen: the Liquid template rendered from the contract fixtures."""

import json
import re
from pathlib import Path

import jsonschema
import pytest
from conftest import DASHBOARD_FIXTURES as FIXTURES
from conftest import fixture, overnight, screen_text
from liquid.exceptions import LiquidError
from screen import main, render

SCHEMA = json.loads(
    (Path(__file__).parents[1] / "schema" / "dashboard.schema.json").read_text()
)


@pytest.mark.parametrize(
    "path", sorted(FIXTURES.glob("*.json")), ids=lambda path: path.stem
)
def test_every_screen_fixture_meets_the_dashboard_contract(path: Path) -> None:
    # Given a fixture the screen is rendered from
    document = json.loads(path.read_text(encoding="utf-8"))

    # When it is checked against the dashboard schema
    # Then it is valid, so the fixtures cannot drift from the contract
    jsonschema.validate(document, SCHEMA)


def test_every_board_appears_in_the_configured_order() -> None:
    # Given the normal fixture
    document = fixture("normal")

    # When the screen is rendered
    text = screen_text(render(document))

    # Then each rail direction, then each tram stop, then each bus stop appears,
    # in the order the feed gives them, each with its first departure or arrival
    expected = [
        "Alder Park Northbound", "17:08", "Northgate",
        "Alder Park Southbound", "17:15", "Southmere",
        "Cedar Vale Northbound", "17:12", "Northgate Low Level",
        "Elm Road Westbound", "17:19", "Westwood",
        "Placeholder Halt", "Due", "Eastfield",
        "AA Alder Park Station", "Southmere", "901 2",
        "BB Birch Lane", "Southmere",
        "K Hazel Road", "Northgate",
        "E Hazel Road", "Eastfield",
    ]  # fmt: skip
    position = 0
    for item in expected:
        found = text.find(item, position)
        assert found >= 0, f"{item!r} missing after {text[position:position + 80]!r}"
        position = found + len(item)


def test_every_board_says_unavailable_when_every_source_failed() -> None:
    # Given a fixture where every rail board, tram stop, bus stop and the
    # weather failed, some of them before ever answering
    document = fixture("all-failed")
    boards = (
        sum(len(board["directions"]) for board in document["rail"])
        + len(document["trams"])
        + len(document["buses"])
    )

    # When the screen is rendered
    text = screen_text(render(document))

    # Then each board says it is unavailable, with when it last answered if it ever
    # did, and the weather says so too: nothing is left blank
    assert text.count("Unavailable") == boards
    assert (
        text.count("last updated 17:05") == boards - 2
    )  # one direction, one stop never answered
    assert "Weather unavailable" in text


def test_a_board_with_nothing_coming_says_so() -> None:
    # Given a rail direction, a tram stop and a bus stop that answered with
    # nothing on its way
    document = fixture("normal")
    document["rail"][2]["directions"][0]["departures"] = []
    document["trams"][0]["arrivals"] = []

    # When the screen is rendered
    text = screen_text(render(document))

    # Then each says so rather than showing an empty board
    assert text.count("No departures") == 1
    assert text.count("No arrivals") == 2  # the tram stop and the bus stop E


def test_the_header_says_when_the_rain_is_expected_to_stop() -> None:
    # Given rain now that the forecast expects to stop at 20:00
    document = fixture("normal")
    document["weather"]["rain_stops_at"] = "2026-12-11T20:00:00+00:00"

    # When the screen is rendered
    text = screen_text(render(document))

    # Then the header says when it is expected to stop
    assert "rain stops ~20:00" in text


def test_the_header_gives_no_rain_stops_time_when_there_is_none() -> None:
    # Given a forecast with no time for the rain to stop
    document = fixture("normal")
    document["weather"]["rain_stops_at"] = None

    # When the screen is rendered
    text = screen_text(render(document))

    # Then the header does not mention the rain stopping
    assert "rain stops" not in text


def test_today_shows_one_row_per_part_of_the_day_above_the_days() -> None:
    # Given a forecast at 17:05 with the Afternoon, Evening and Overnight
    document = fixture("normal")

    # When the screen is rendered
    text = screen_text(render(document))

    # Then the header words the conditions finely
    assert "8° Light rain" in text
    # And each part of the day has a row with its name, high, rain chance and
    # conditions, before the following days
    afternoon = text.index("Afternoon 8° 60% Light rain")
    assert afternoon < text.index("Evening 7° 60% Light rain")
    overnight = text.index("Overnight 5° Partly cloudy")
    assert overnight < text.index("Sat 9° / 3° 50% Clear")


@pytest.mark.parametrize(
    ("icon", "shown"),
    [
        ("clear", "0% "),
        ("clear_night", "0% "),
        ("partly_cloudy", "0% "),
        ("cloudy", "0% "),
        ("fog", "0% "),
        ("drizzle", ""),
        ("rain", ""),
        ("snow", ""),
        ("thunder", ""),
    ],
)
def test_no_chance_of_rain_is_left_out_only_where_the_forecast_is_wet(
    icon: str, shown: str
) -> None:
    # Given the Evening and Saturday each forecast with no chance of rain
    document = fixture("normal")
    evening, saturday = document["weather"]["parts"][1], document["weather"]["days"][1]
    for row in (evening, saturday):
        row.update(rain_pct=0, icon=icon, conditions="As forecast")

    # When the screen is rendered
    text = screen_text(render(document))

    # Then both say 0%, unless their conditions are wet, which 0% would contradict
    assert f"Evening {evening['high_c']}° {shown}As forecast" in text
    days = f"Sat {saturday['high_c']}° / {saturday['low_c']}°"
    assert f"{days} {shown}As forecast" in text


def test_stale_weather_is_marked_with_when_it_last_answered() -> None:
    # Given weather whose latest fetch failed, so the 16:41 forecast is served
    document = fixture("stale-weather")

    # When the screen is rendered
    text = screen_text(render(document))

    # Then the weather is marked stale, with the time of its last good fetch
    assert "STALE · 16:41" in text


def test_the_template_job_fails_on_a_liquid_syntax_error(tmp_path: Path) -> None:
    # Given a template with an unclosed tag
    broken = tmp_path / "broken.liquid"
    broken.write_text("{% for board in source_1.rail %}{{ board.station }}", "utf-8")

    # When the template job renders a fixture with it
    code = main(
        [
            "--template",
            str(broken),
            "--out",
            str(tmp_path),
            str(FIXTURES / "normal.json"),
        ]
    )

    # Then it fails before taking any picture
    assert code == 1
    assert not list(tmp_path.glob("*.png"))


def test_a_misspelt_field_in_the_template_fails_rather_than_rendering_blank(
    tmp_path: Path,
) -> None:
    # Given a template naming a field the document does not have
    misspelt = tmp_path / "misspelt.liquid"
    misspelt.write_text("{{ source_1.weather.stael }}", "utf-8")

    # When the screen is rendered with it
    # Then rendering fails instead of leaving that text blank
    with pytest.raises(LiquidError):
        render(fixture("normal"), misspelt)


def test_a_train_delayed_with_no_expected_time_says_delayed() -> None:
    # Given a train the board shows as delayed, with no expected time
    document = fixture("normal")

    # When the screen is rendered
    text = screen_text(render(document))

    # Then its status reads "Delayed" rather than an empty time
    assert "17:12 Northgate Low Level Delayed" in text


def test_a_tram_stop_shows_its_three_soonest_trams_whichever_way_they_go() -> None:
    # Given a tram stop with trams due both ways
    document = fixture("normal")

    # When the screen is rendered
    text = screen_text(render(document))

    # Then one card, titled with the stop alone, shows the three soonest trams with
    # where each is heading, and no later ones
    card = text[text.index("Placeholder Halt") : text.index("AA Alder Park Station")]
    assert "Inbound" not in card and "Outbound" not in card
    position = 0
    for item in ["Due", "Eastfield", "9 min", "Westwood", "11 min", "Eastfield"]:
        found = card.find(item, position)
        assert found >= 0, f"{item!r} missing after {card[position:position + 80]!r}"
        position = found + len(item)
    assert "19 min" not in card


@pytest.mark.parametrize(
    "days",
    [pytest.param(1, id="today only"), pytest.param(0, id="no forecast")],
)
def test_upcoming_is_left_out_by_day_when_there_are_no_later_days(days: int) -> None:
    # Given an afternoon, with a forecast that has no days after today
    document = fixture("normal")
    document["weather"]["days"] = document["weather"]["days"][:days]

    # When the screen is rendered
    text = screen_text(render(document))

    # Then there is no empty Upcoming heading
    assert "Upcoming" not in text


def test_a_rail_directions_label_is_shown_as_written() -> None:
    # Given a direction whose label already says where it goes
    document = fixture("normal")
    document["rail"][0]["directions"][0]["label"] = "to Northgate"

    # When the screen is rendered
    text = screen_text(render(document))

    # Then the card's title says it once, as written
    assert "to Northgate" in text
    assert "to to" not in text


def test_a_bus_stops_destinations_are_joined_with_a_small_or() -> None:
    # Given a stop whose destinations TfL joins with a capital "Or"
    document = fixture("normal")
    document["buses"][0]["towards"] = "Orchard Vale, Ashby Or Fernhill"

    # When the screen is rendered
    text = screen_text(render(document))

    # Then it reads as English, and names that begin the same way are left alone
    assert "Orchard Vale, Ashby or Fernhill" in text


def test_the_weather_is_split_into_today_and_upcoming() -> None:
    # Given a forecast for today (Friday) and the following days
    document = fixture("normal")
    today, tomorrow = document["weather"]["days"][:2]

    # When the screen is rendered
    text = screen_text(render(document))

    # Then Today carries today's high and low, given nowhere else, then the parts of
    # the day, and Upcoming lists the following days without today
    today_section = text[text.index("Today") : text.index("Upcoming")]
    upcoming = text[text.index("Upcoming") :]
    assert f"Today {today['high_c']}° / {today['low_c']}° Afternoon" in today_section
    header = text[: text.index("Today")]
    assert f"H {today['high_c']}°" not in header
    assert f"L {today['low_c']}°" not in header
    assert "Sat" in upcoming
    assert f"{tomorrow['high_c']}° / {tomorrow['low_c']}°" in upcoming
    assert "Fri " not in upcoming


def test_upcoming_starts_with_the_day_about_to_begin_during_the_overnight() -> None:
    # Given 01:59 on a Friday, in the Overnight that ends Thursday
    document = overnight(fixture("normal"))
    friday = document["weather"]["days"][0]
    high_low = f"{friday['high_c']}° / {friday['low_c']}°"

    # When the screen is rendered
    text = screen_text(render(document))

    # Then Upcoming lists Friday, then every later day of the forecast, and the Today
    # heading keeps Friday's high and low
    upcoming = text[text.index("Upcoming") : text.index("Travel Disruptions")]
    assert re.findall(r"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\b", upcoming) == [
        "Fri",
        "Sat",
        "Sun",
        "Mon",
    ]
    assert f"Fri {high_low}" in upcoming
    assert f"Today {high_low} Overnight" in text


def test_upcoming_lists_the_only_day_of_the_forecast_during_the_overnight() -> None:
    # Given 01:59 on a Friday, with a forecast of that day alone
    document = overnight(fixture("normal"))
    document["weather"]["days"] = document["weather"]["days"][:1]

    # When the screen is rendered
    text = screen_text(render(document))

    # Then Upcoming lists Friday
    assert "Upcoming Fri" in text


def test_there_is_no_upcoming_heading_overnight_without_a_forecast_day() -> None:
    # Given 01:59, with an Overnight but no days left in the forecast
    document = overnight(fixture("normal"))
    document["weather"]["days"] = []

    # When the screen is rendered
    text = screen_text(render(document))

    # Then there is no empty Upcoming heading
    assert "Upcoming" not in text


@pytest.mark.parametrize(
    ("time", "names"),
    [
        pytest.param("06:00", ["Morning", "Afternoon", "Evening"], id="at 06:00"),
        pytest.param("23:59", ["Evening", "Overnight"], id="before midnight"),
    ],
)
def test_upcoming_starts_with_the_following_day_once_the_morning_begins(
    time: str, names: list[str]
) -> None:
    # Given a time on Friday after its Morning has begun
    document = fixture("normal")
    document["generated_at"] = f"2026-12-11T{time}:00+00:00"
    part = document["weather"]["parts"][0]
    document["weather"]["parts"] = [{**part, "name": name} for name in names]

    # When the screen is rendered
    text = screen_text(render(document))

    # Then Upcoming starts with Saturday
    assert "Upcoming Sat" in text


def test_a_disrupted_cards_title_shows_its_status_after_its_name() -> None:
    # Given a station and a tram stop whose lines are disrupted, and others whose are
    # not
    document = fixture("normal")
    document["rail"][0]["line_status"] = "Part closure"
    document["rail"][0]["directions"][0]["label"] = "to Ashby"
    document["trams"][0]["line_status"] = "Minor delays"

    # When the screen is rendered
    text = screen_text(render(document))

    # Then each of the station's directions and the tram stop shows its status, and
    # the undisrupted station's title is as before
    assert "Alder Park Part closure to Ashby" in text
    assert "Alder Park Part closure Southbound" in text
    assert "Placeholder Halt Minor delays" in text
    assert "Cedar Vale Northbound" in text


@pytest.mark.parametrize(
    ("first", "last", "days"),
    [
        pytest.param("2026-12-17", "2026-12-17", "Thu 17 Dec", id="one day"),
        pytest.param("2026-12-29", "2026-12-31", "29\u201331 Dec", id="one month"),
        pytest.param(
            "2026-12-31", "2027-01-01", "31 Dec\u20131 Jan", id="across two months"
        ),
    ],
)
def test_disruptions_are_listed_below_upcoming_with_their_days(
    first: str, last: str, days: str
) -> None:
    # Given a station with a planned closure
    document = fixture("normal")
    document["disruptions"] = [
        {
            "station": "Alder Park",
            "line": "Heron",
            "from": first,
            "to": last,
            "summary": "No service between Alder Park & Ashby.",
        }
    ]

    # When the screen is rendered
    text = screen_text(render(document))

    # Then the section follows Upcoming, with the station, the days and the summary
    section = text[text.index("Upcoming") :]
    assert (
        f"Travel Disruptions Alder Park {days} No service between Alder Park & Ashby."
        in section
    )
    assert "No known disruptions" not in text


@pytest.mark.parametrize("name", ["normal", "all-failed"])
def test_the_disruptions_section_says_when_none_are_known(name: str) -> None:
    # Given no known disruptions, with a forecast or without one
    document = fixture(name)
    document["disruptions"] = []

    # When the screen is rendered
    text = screen_text(render(document))

    # Then the section is there and says so
    assert "Travel Disruptions No known disruptions" in text
