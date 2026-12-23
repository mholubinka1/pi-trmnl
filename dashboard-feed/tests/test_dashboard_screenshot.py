"""The dashboard screen as the Kindle sees it: rendered in Chromium at its size."""

import re
from pathlib import Path
from typing import Any

import pytest
import screen
from conftest import DASHBOARD_FIXTURES as FIXTURES
from conftest import fixture, overnight
from PIL import Image
from playwright.sync_api import Page, Route, sync_playwright
from screen import main, open_screen, render, shoot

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


_HEADER_FITS = """() => {
  const header = document.querySelector('#dash .header');
  const date = header.querySelector('.nw');
  return date.scrollWidth <= date.clientWidth
    && header.scrollHeight <= header.clientHeight;
}"""


def the_fullest_header() -> dict[str, Any]:
    """The longest date beside the longest conditions, with rain to stop, a UV index,
    air quality and pollen all as long as they come, and the widest bin day."""
    document = fixture("maximum")
    document["generated_at"] = "2026-09-30T20:05:00+01:00"  # Wednesday 30 September
    document["bins"]["date"] = "2027-05-12"  # Wed 12 May, in DejaVu Sans
    weather = document["weather"]
    assert weather["rain_stops_at"] and weather["uv_index"] and weather["pollen"]
    weather["current"]["conditions"] = "Heavy showers"  # the widest in DejaVu Sans
    weather["current"]["temp_c"] = weather["days"][0]["high_c"] = -10
    weather["days"][0]["low_c"] = -10
    return document


def test_the_fullest_header_shows_the_whole_date_and_all_its_weather() -> None:
    # Given the fullest header, with every bin due
    document = the_fullest_header()
    assert len(document["bins"]["bins"]) == 5

    # When the screen is rendered in the browser
    with open_screen(render(document)) as page:
        fits = page.evaluate(_HEADER_FITS)

    # Then the date is not cut short, and no weather runs out of the header
    assert fits


_BIN_LINE = """() => {
  const find = selector => document.querySelector('#dash .header ' + selector);
  const box = selector => find(selector).getBoundingClientRect();
  const bins = box('.bins'), date = box('.date');
  const meets = other => bins.left < other.right && other.left < bins.right
    && bins.top < other.bottom && other.top < bins.bottom;
  return {
    whole: find('.bins').scrollWidth <= find('.bins').clientWidth,
    under_the_date: Math.abs(bins.left - date.left) < 1 && bins.top >= date.top + 20,
    over_the_weather: ['.temp', '.line', '.air'].some(s => meets(box(s))),
  };
}"""


@pytest.mark.parametrize(
    ("bins", "whole"),
    [
        (["Recycling", "Refuse", "Food"], True),
        (["Recycling", "Paper", "Food"], True),
        (
            ["Recycling", "Paper", "Refuse", "Food", "Garden", "Small Electricals"],
            False,
        ),
    ],
    ids=["three bins", "three others", "every bin and a new one"],
)
def test_the_bin_line_keeps_to_its_own_room_under_the_date(
    bins: list[str], whole: bool
) -> None:
    # Given the fullest header, with a usual collection or one of every bin
    # and a new one the table does not shorten
    document = the_fullest_header()
    document["bins"]["bins"] = bins

    # When the screen is rendered in the browser
    with open_screen(render(document)) as page:
        line = page.evaluate(_BIN_LINE)

    # Then it starts under the date and never runs over the weather: a usual
    # collection shows whole, and only the longest is cut short
    assert line == {"whole": whole, "under_the_date": True, "over_the_weather": False}


_AIR_LINE = """() => {
  const air = document.querySelector('#dash .header .air');
  const room = air.getBoundingClientRect();
  const shows = text => {
    const walk = document.createTreeWalker(air, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) {
      const start = walk.currentNode.data.indexOf(text);
      if (start < 0) continue;
      const range = document.createRange();
      range.setStart(walk.currentNode, start);
      range.setEnd(walk.currentNode, start + text.length);
      const box = range.getBoundingClientRect();
      return box.left >= room.left - 1 && box.right <= room.right + 1
        && box.top < room.bottom && box.bottom > room.top;
    }
    return false;
  };
  return {level: shows('Very high'), type: shows('mugwort')};
}"""


@pytest.mark.parametrize(
    ("bins", "type_shown"),
    [
        (["Food"], True),
        (["Recycling", "Paper", "Refuse", "Food", "Garden"], False),
        (
            ["Recycling", "Paper", "Refuse", "Food", "Garden", "Small Electricals"],
            False,
        ),
    ],
    ids=["one bin", "every bin", "every bin and a new one"],
)
def test_the_pollen_type_gives_way_only_when_the_bins_need_its_room(
    bins: list[str], type_shown: bool
) -> None:
    # Given the longest air line, beside a short collection or a long one
    document = the_fullest_header()
    document["bins"]["bins"] = bins

    # When the screen is rendered in the browser
    with open_screen(render(document)) as page:
        shown = page.evaluate(_AIR_LINE)

    # Then the pollen level always shows, and its type only beside the short one
    assert shown == {"level": True, "type": type_shown}


def a_screen_of(cards: int) -> dict[str, Any]:
    """The fullest screen, cut down to its last cards: the tram stop and the rail
    directions before it."""
    document = fixture("maximum")
    directions = [
        {**board, "directions": [direction]}
        for board in document["rail"]
        for direction in board["directions"]
    ]
    document["rail"] = directions[1 - cards :]
    return document


_BUSES = """() => {
  const box = e => e.getBoundingClientRect();
  const cards = [...document.querySelectorAll('#dash .grid .card')];
  const panel = document.querySelector('#dash .buses');
  const row = panel.querySelector('.bus');
  const name = [...row.querySelector('.who').childNodes]
    .filter(n => n.nodeType === Node.TEXT_NODE && n.data.trim())[0];
  const range = document.createRange();
  range.selectNodeContents(name);
  return {
    gap: box(panel).top - Math.max(...cards.map(c => box(c).bottom)),
    bottom: box(panel).bottom,
    text: parseFloat(getComputedStyle(row).fontSize),
    under: box(row.querySelector('.toward')).top >= range.getBoundingClientRect().bottom - 2,
    whole: [row.querySelector('.who'), row.querySelector('.toward')]
      .every(e => e.scrollWidth <= e.clientWidth),
  };
}"""


@pytest.mark.parametrize("cards", [5, 6])
def test_the_buses_fill_the_gap_below_a_few_cards_with_larger_rows(
    tmp_path: Path, cards: int
) -> None:
    # Given 6 cards or fewer above 5 bus stops, whose names are as long as they come
    document = a_screen_of(cards)
    assert len(document["buses"]) == 5
    document["buses"][0]["towards"] = "Fernhill Palace, Ashbys End Or Oldwood Junction"

    # When the screen is rendered in the browser
    with open_screen(render(document)) as page:
        buses = page.evaluate(_BUSES)

    # Then the bus panel starts just below the cards and still ends where it did, its
    # text is larger, and each destination is whole, under its stop's name
    assert 8 <= buses["gap"] <= 12
    assert 1050 <= buses["bottom"] <= 1056
    assert buses["text"] >= 24
    assert buses["under"] and buses["whole"]
    assert shoot(render(document), tmp_path / "few.png") == []


@pytest.mark.parametrize("cards", [7, 8])
def test_the_bus_rows_stay_on_one_line_below_a_full_grid(cards: int) -> None:
    # Given 7 or 8 cards, which leave no gap above the buses
    document = a_screen_of(cards)

    # When the screen is rendered in the browser
    with open_screen(render(document)) as page:
        buses = page.evaluate(_BUSES)

    # Then the panel keeps clear of the cards, with each destination beside its stop
    assert 8 <= buses["gap"] <= 12
    assert not buses["under"]


_GAP_ABOVE_UPDATED = """() => {
  const last = [...document.querySelectorAll('#dash .disruption')].pop();
  const updated = document.querySelector('#dash .updated');
  return updated.getBoundingClientRect().top - last.getBoundingClientRect().bottom;
}"""


_DISRUPTION_LINES = """() => [...document.querySelectorAll('#dash .disruption .what')]
  .map(e => Math.round(e.getBoundingClientRect().height
    / parseFloat(getComputedStyle(e).lineHeight)))"""


def lay_out_long_disruptions(
    document: dict[str, Any], count: int
) -> tuple[list[int], float]:
    """The lines each of count long disruptions takes on the document's screen, and the
    gap between the last one and the time updated."""
    long = {**fixture("maximum")["disruptions"][0], "summary": "No trains here. " * 40}
    with open_screen(render({**document, "disruptions": [long] * count})) as page:
        return page.evaluate(_DISRUPTION_LINES), page.evaluate(_GAP_ABOVE_UPDATED)


@pytest.mark.parametrize(
    ("weather", "days", "count", "lines"),
    [
        ("normal", 4, 1, 6),
        ("normal", 4, 3, 6),
        ("maximum", 7, 3, 5),
        ("maximum", 7, 4, 3),
        ("maximum", 7, 5, 2),
        ("maximum", 7, 8, 1),
        ("normal", 1, 8, 3),  # today only, so no Upcoming heading
    ],
)
def test_disruptions_wrap_into_the_room_left_in_their_column(
    weather: str, days: int, count: int, lines: int
) -> None:
    # Given long disruptions, few or many, below a short or the longest forecast
    document = fixture(weather)
    document["weather"]["days"] = document["weather"]["days"][:days]
    assert len(document["weather"]["days"]) == days

    # When the screen is rendered in the browser
    shown, gap = lay_out_long_disruptions(document, count)

    # Then each takes the lines there is room for, up to six, clear of the time updated
    assert shown == [lines] * count
    assert gap >= 0


@pytest.mark.parametrize(
    ("days", "count", "lines"),
    [
        pytest.param(7, 5, 2, id="longest forecast"),
        pytest.param(7, 8, 1, id="longest forecast and most disruptions"),
        pytest.param(1, 8, 2, id="only the current day"),
    ],
)
def test_disruptions_fit_below_the_extra_upcoming_day_during_the_overnight(
    days: int, count: int, lines: int
) -> None:
    # Given 01:59, when Upcoming lists the current day too, and long disruptions
    document = overnight(fixture("maximum"))
    document["weather"]["days"] = document["weather"]["days"][:days]

    # When the screen is rendered in the browser
    shown, gap = lay_out_long_disruptions(document, count)

    # Then each takes the lines there is room for, clear of the time updated
    assert shown == [lines] * count
    assert gap >= 0


def test_a_web_address_in_a_disruption_wraps_inside_its_column() -> None:
    # Given a disruption holding a web address wider than the column
    document = fixture("normal")
    document["disruptions"][0]["summary"] = "https://example.com/" + "closure" * 12

    # When the screen is rendered in the browser
    with open_screen(render(document)) as page:
        wide = page.evaluate(
            """() => [...document.querySelectorAll('#dash .disruption .what')]
              .some(e => e.scrollWidth > e.clientWidth)"""
        )

    # Then none of it runs out of sight
    assert not wide


# The innermost element holding exactly the text, so not a box that holds only it.
_HEADING_RULE = """heading => {
  const box = [...document.querySelectorAll('#dash *')]
    .filter(e => e.textContent.trim() === heading).pop().parentElement;
  const style = getComputedStyle(box);
  return style.borderTopWidth + ' ' + style.borderTopStyle + ' ' + style.borderTopColor;
}"""

_ROW_TOP = """name => [...document.querySelectorAll('#dash *')]
  .filter(e => e.textContent.trim() === name).pop().getBoundingClientRect().top"""


def test_upcoming_has_a_rule_above_it_and_shorter_rows() -> None:
    # Given a forecast for today and the following days
    with open_screen(render(fixture("normal"))) as page:
        # When the screen is rendered in the browser
        rule = page.evaluate(_HEADING_RULE, "Upcoming")
        pitch = page.evaluate(_ROW_TOP, "Sun") - page.evaluate(_ROW_TOP, "Sat")

    # Then the Upcoming heading has a black 2px rule above it, like the column's
    # edge above Today, and each following day takes half the height it did
    assert rule == "2px solid rgb(0, 0, 0)"
    assert 39 <= pitch <= 41


_COLOURS = """text => {
  const style = getComputedStyle([...document.querySelectorAll('#dash *')]
    .filter(e => e.textContent.trim() === text).pop());
  return style.color + ' on ' + style.backgroundColor;
}"""


def test_a_line_status_is_inverted_like_a_delayed_train() -> None:
    # Given a station whose line is disrupted
    document = fixture("normal")
    document["rail"][0]["line_status"] = "Part closure"

    # When the screen is rendered in the browser
    with open_screen(render(document)) as page:
        colours = page.evaluate(_COLOURS, "Part closure")

    # Then its status stands out, white on black
    assert colours == "rgb(255, 255, 255) on rgb(0, 0, 0)"


_NAME_WIDTHS = """() => [...document.querySelectorAll('#dash .card .title .b')]
  .map(e => e.getBoundingClientRect().width)"""


def test_a_long_status_leaves_room_to_read_which_station_it_is() -> None:
    # Given cards whose name, status and direction are all as long as they come
    document = fixture("maximum")

    # When the screen is rendered in the browser
    with open_screen(render(document)) as page:
        widths = page.evaluate(_NAME_WIDTHS)

    # Then every card still shows about a dozen letters of its name
    assert min(widths[:8]) >= 110


_FIRST_DIRECTION_FITS = """() => {
  const to = document.querySelector('#dash .card .title .to');
  return to.scrollWidth <= to.clientWidth;
}"""


def test_a_direction_beside_a_status_is_not_cut_while_there_is_room() -> None:
    # Given a disrupted station with a short name and a longish direction
    document = fixture("maximum")
    station = document["rail"][0]
    station["station"] = "Fernhill"
    station["line_status"] = "Part closure"
    station["directions"][0]["label"] = "to Ashby and Westerton"

    # When the screen is rendered in the browser
    with open_screen(render(document)) as page:
        fits = page.evaluate(_FIRST_DIRECTION_FITS)

    # Then the whole direction shows
    assert fits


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


@pytest.mark.parametrize(
    "name",
    [".rail .title .b", ".rail .row .dest", ".tfl .title .b", ".tfl .bus .who"],
    ids=["station", "train's destination", "tram stop", "bus stop"],
)
def test_a_cut_off_name_ends_in_plain_dots_not_the_screen_fonts_own(name: str) -> None:
    # Given names too long for their places, on the screen as it is and on one whose
    # screen fonts draw "…" themselves: as an arrow in the Rail Alphabet look-alike,
    # and run together into a line in bold Railway
    html = render(fixture("maximum"))
    css = (FONTS / "screen.css").read_text(encoding="utf-8")
    own_dots = re.sub(r"unicode-range:[^;]*;", "", css)
    link = '<link rel="stylesheet" href="http://dashboard-feed:8080/fonts/screen.css">'
    assert own_dots != css and link in html

    # When both are drawn
    pictures = []
    for styles in (css, own_dots):
        with open_screen(html.replace(link, f"<style>{styles}</style>")) as page:
            shown = page.locator(f"#dash {name}").first
            assert shown.evaluate("e => e.scrollWidth > e.clientWidth")
            pictures.append(shown.screenshot())

    # Then the name is cut off with dots from another font
    assert pictures[0] != pictures[1]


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


def test_every_screen_font_is_fetched_even_before_any_board_needs_it() -> None:
    # Given a screen with no rail, tram or bus boards, so no text yet needs a screen
    # font: Terminus photographs once the network goes quiet, and a font first
    # asked for when the page is painted would be fetched too late
    document = fixture("normal")
    document.update(rail=[], trams=[], buses=[])
    html = render(document)

    # When the screen is drawn
    with screen.open_screen(html) as page:
        loaded = page.evaluate(
            """() => [...document.fonts].filter(f => f.status === 'loaded')
              .map(f => f.family.replaceAll('"', '') + ' ' + f.weight)"""
        )

    # Then every screen font was fetched anyway, as soon as the stylesheet arrived
    assert sorted(loaded) == ["Rail Alphabet 400", "Rail Alphabet 700", "Railway 400"]


def a_framework_styling(class_names: set[str]) -> str:
    """A stylesheet like the TRMNL framework Terminus wraps every screen in: its own
    rules for class names the template also uses, more specific than the template's."""
    rules = "".join(
        f":root body .{name} {{ font-family: serif; font-size: 40px; font-weight: 100;"
        " line-height: 3; letter-spacing: 4px; text-transform: uppercase; color: #888;"
        " border: 5px dotted #000; margin: 9px; padding: 9px; }"
        for name in sorted(class_names)
    )
    return f"<style>{rules}</style>"


def test_terminuss_page_framework_does_not_change_the_screen() -> None:
    # Given the normal screen, and the same screen inside a page whose framework
    # styles every class name the template uses
    html = render(fixture("normal"))
    template = screen.TEMPLATE.read_text(encoding="utf-8")
    class_names = {
        name
        for attribute in re.findall(r'class="([^"]*)"', template)
        for name in re.sub(r"{%.*?%}|{{.*?}}", " ", attribute).split()
    }
    framed = html.replace("<body>", "<body>" + a_framework_styling(class_names), 1)

    # When both are drawn
    with screen.open_screen(html) as page:
        plain = page.screenshot()
    with screen.open_screen(framed) as page:
        inside_the_framework = page.screenshot()

    # Then they look the same
    assert inside_the_framework == plain


def test_the_screen_holds_a_request_open_until_its_fonts_are_drawn() -> None:
    # Given the normal screen, and a feed that never answers a settle request:
    # Terminus photographs as soon as no request is left open
    html = render(fixture("normal"))
    settle = "http://dashboard-feed:8080/fonts/settle"
    held: list[Route] = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 1448, "height": 1072})
            page.route(settle, held.append)
            page.route("http://dashboard-feed:8080/fonts/*.*", screen._serve_font)

            # When the screen is drawn
            with page.expect_event(
                "requestfailed", lambda request: request.url == settle, timeout=5000
            ):
                page.set_content(html)
            loaded = page.evaluate(
                "() => [...document.fonts].filter(f => f.status === 'loaded').length"
            )
        finally:
            browser.close()

    # Then it asked the feed to hold a request, and cancelled it itself only once
    # every screen font had loaded
    assert len(held) == 1
    assert loaded == 3
