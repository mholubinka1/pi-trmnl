"""The dashboard screen as the Kindle sees it: rendered in Chromium at its size."""

from pathlib import Path

import pytest
from conftest import DASHBOARD_FIXTURES as FIXTURES
from conftest import fixture
from PIL import Image
from screen import main, render, shoot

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
