"""The dashboard screen as the Kindle sees it: rendered in Chromium at its size."""

from pathlib import Path

import pytest
import screen
from conftest import DASHBOARD_FIXTURES as FIXTURES
from conftest import fixture
from PIL import Image
from playwright.sync_api import Page
from screen import main, render, shoot

from dashboard_feed.feed import FONTS

pytestmark = pytest.mark.browser

KINDLE_SIZE = (1448, 1072)


def test_the_normal_screen_is_a_kindle_sized_picture_in_16_greys(
    tmp_path: Path,
) -> None:
    # Given the normal fixture
    png = tmp_path / "normal.png"

    # When the screen is photographed
    overflowing = shoot(render(fixture("normal")), png)

    # Then nothing overflows, and the picture is the Kindle's size in at most 16 greys
    assert overflowing == []
    with Image.open(png) as picture:
        assert picture.size == KINDLE_SIZE
        assert picture.mode == "L"
        assert len(picture.getcolors(256) or []) <= 16


def test_the_fullest_screen_the_config_allows_does_not_overflow(
    tmp_path: Path,
) -> None:
    # Given 8 cards and 5 bus stops, every name and destination as long as they come
    document = fixture("maximum")

    # When the screen is photographed
    overflowing = shoot(render(document), tmp_path / "maximum.png")

    # Then every board fits its place; long names are ellipsised, as the layout allows
    assert overflowing == []


def test_a_screen_with_more_boards_than_fit_is_reported_as_overflowing(
    tmp_path: Path,
) -> None:
    # Given 10 cards and 6 bus stops, more than the screen holds
    document = fixture("oversized")

    # When the screen is photographed
    overflowing = shoot(render(document), tmp_path / "oversized.png")

    # Then the overflow is reported
    assert overflowing


def test_a_bus_row_clipped_on_the_right_is_reported_as_overflowing(
    tmp_path: Path,
) -> None:
    # Given bus arrivals whose route badges are wider than the row
    document = fixture("overwide")

    # When the screen is photographed
    overflowing = shoot(render(document), tmp_path / "overwide.png")

    # Then the sideways overflow is reported
    assert overflowing


def test_the_template_job_fails_when_any_fixture_overflows(tmp_path: Path) -> None:
    # Given the normal and the oversized fixtures
    fixtures = [str(FIXTURES / "normal.json"), str(FIXTURES / "oversized.json")]

    # When the template job renders them
    code = main(["--out", str(tmp_path), *fixtures])

    # Then it fails, and still leaves a picture of each for review
    assert code == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["normal.png", "oversized.png"]


def fonts_drawn(page: Page, selector: str) -> set[str]:
    """The fonts Chromium drew the first element matching selector's own text in."""
    cdp = page.context.new_cdp_session(page)
    cdp.send("DOM.enable")
    cdp.send("CSS.enable")
    root = cdp.send("DOM.getDocument")["root"]["nodeId"]
    node = cdp.send("DOM.querySelector", {"nodeId": root, "selector": selector})
    fonts = cdp.send("CSS.getPlatformFontsForNode", {"nodeId": node["nodeId"]})
    return {font["familyName"] for font in fonts["fonts"]}


def test_each_board_is_set_in_its_operators_font() -> None:
    # Given the normal fixture, with rail, tram and bus boards
    html = render(fixture("normal"))

    # When the screen is drawn
    with screen.open_screen(html) as page:
        rail_names = fonts_drawn(page, ".rail .title .b")
        rail_destinations = fonts_drawn(page, ".rail .row .dest")
        tram_destinations = fonts_drawn(page, ".tfl .row .dest")
        bus_stops = fonts_drawn(page, ".tfl .bus .who")
        clock = fonts_drawn(page, ".header .clock")

    # Then rail is in the Rail Alphabet look-alike, Dark for bold and Light otherwise,
    # TfL boards are in Railway, and the header keeps its own font
    assert rail_names == {"BritishRailDarkNormal"}
    assert rail_destinations == {"BritishRailLightNormal"}
    assert tram_destinations == {"Railway"}
    assert "Railway" in bus_stops
    assert not clock & {"BritishRailDarkNormal", "BritishRailLightNormal", "Railway"}


def test_a_screen_font_that_fails_to_load_is_reported(tmp_path: Path) -> None:
    # Given a screen whose Railway font cannot be fetched
    css = (FONTS / "screen.css").read_text(encoding="utf-8")
    html = render(fixture("normal")).replace(
        '<link rel="stylesheet" href="http://dashboard-feed:8080/fonts/screen.css">',
        "<style>" + css.replace("/fonts/Railway.otf", "/fonts/gone.otf") + "</style>",
    )

    # When the screen is photographed
    problems = shoot(html, tmp_path / "normal.png")

    # Then the missing font is reported, so the template job fails
    assert any("Railway" in problem for problem in problems)
