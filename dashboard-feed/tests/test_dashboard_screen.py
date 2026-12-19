"""The dashboard screen: the Liquid template rendered from the contract fixtures."""

import json
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from conftest import DASHBOARD_FIXTURES as FIXTURES
from conftest import fixture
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


class _Text(HTMLParser):
    """Collects the text a reader sees, leaving out styles and scripts."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in ("style", "script"):
            self._hidden += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in ("style", "script"):
            self._hidden -= 1

    def handle_data(self, data: str) -> None:
        if not self._hidden and data.strip():
            self.parts.append(" ".join(data.split()))


def screen_text(html: str) -> str:
    """The rendered screen's visible text, as one line."""
    parser = _Text()
    parser.feed(html)
    return " ".join(parser.parts)


def test_every_board_appears_in_the_configured_order() -> None:
    # Given the normal fixture
    document = fixture("normal")

    # When the screen is rendered
    text = screen_text(render(document))

    # Then each rail direction, then each tram direction, then each bus stop appears,
    # in the order the feed gives them, each with its first departure or arrival
    expected = [
        "Alder Park to Northbound", "17:08", "Northgate",
        "Alder Park to Southbound", "17:15", "Southmere",
        "Cedar Vale to Northbound", "17:12", "Northgate Low Level",
        "Elm Road to Westbound", "17:19", "Westwood",
        "Placeholder Halt to Westwood", "9 min", "Westwood",
        "Placeholder Halt to Eastfield", "Due", "Eastfield",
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
    # Given a fixture where every rail board, tram direction, bus stop and the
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
    # Given a rail direction, a tram direction and a bus stop that answered with
    # nothing on its way
    document = fixture("normal")
    document["rail"][2]["directions"][0]["departures"] = []
    document["trams"][1]["arrivals"] = []

    # When the screen is rendered
    text = screen_text(render(document))

    # Then each says so rather than showing an empty board
    assert text.count("No departures") == 1
    assert text.count("No arrivals") == 2  # the tram direction and the bus stop E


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


def test_the_next_hours_are_listed_above_the_days_in_finer_words() -> None:
    # Given a forecast with hourly slots from 18:00
    document = fixture("normal")

    # When the screen is rendered
    text = screen_text(render(document))

    # Then the header words the conditions finely
    assert "8° Light rain" in text
    # And the hours come before the days, each with its conditions in words
    first_hour = text.index("18:00 7° 60% Light rain")
    assert "23:00 5° Clear" in text
    assert first_hour < text.index("Fri 10° / 4° 60% Light rain")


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


def test_a_tram_direction_with_nothing_due_is_still_told_apart_by_its_direction() -> (
    None
):
    # Given a tram stop whose inbound direction has nothing due, so the feed knows
    # neither its stop name nor where it is heading
    document = fixture("normal")
    document["trams"][1].update(stop=None, towards=None, arrivals=[])

    # When the screen is rendered
    text = screen_text(render(document))

    # Then that card is named by its direction
    assert "Tram stop to Inbound" in text
