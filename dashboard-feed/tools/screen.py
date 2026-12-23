"""Dev-only: renders the packaged dashboard.liquid from a dashboard document; never in the image."""

import argparse
import json
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from typing import Any

from liquid import Environment, StrictUndefined
from liquid.exceptions import LiquidError
from PIL import Image
from playwright.sync_api import Page, Route, ViewportSize, sync_playwright

from dashboard_feed.feed import FONT_TYPES, FONTS

TEMPLATE = (
    Path(__file__).parent.parent
    / "src"
    / "dashboard_feed"
    / "templates"
    / "dashboard.liquid"
)

_PAGE = (
    '<!DOCTYPE html><html><head><meta charset="utf-8"><title>dashboard</title>'
    "<style>html,body{margin:0;background:#fff}</style></head><body>{fragment}</body></html>"
)


def render(document: dict[str, Any], template: Path = TEMPLATE) -> str:
    """The full HTML page for a document; raises on Liquid errors and undefined variables."""
    env = Environment(undefined=StrictUndefined)
    fragment = env.parse(template.read_text(encoding="utf-8")).render(
        {"source_1": document}
    )
    return _PAGE.replace("{fragment}", fragment)


_SIZE = ViewportSize(width=1448, height=1072)
_OVERFLOWING = """() => [...document.querySelectorAll('*')]
  .filter(e => e.clientHeight > 0 && ((e.scrollHeight > e.clientHeight && !e.classList.contains('cut'))
    || (e.scrollWidth > e.clientWidth && !e.classList.contains('nw'))))
  .map(e => (e.className || e.tagName) + ': ' + e.textContent.trim().slice(0, 40))"""


_FONT_URLS = "http://dashboard-feed:8080/fonts/**"
_UNLOADED_FONTS = """() => [...document.fonts].filter(f => f.status === 'error')
  .map(f => 'font failed to load: ' + f.family + ' ' + f.weight)"""


def _serve_font(route: Route) -> None:
    """Answer a font request from the package as the feed would; abort any other."""
    name = route.request.url.rsplit("/", 1)[1]
    if name in FONT_TYPES:
        route.fulfill(
            body=(FONTS / name).read_bytes(),
            content_type=FONT_TYPES[name],
            headers={"Access-Control-Allow-Origin": "*"},
        )
    else:
        route.abort()


@contextmanager
def open_screen(html: str) -> Iterator[Page]:
    """A page at the Kindle's size showing html with its fonts loaded."""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page(viewport=_SIZE)
            page.route(_FONT_URLS, _serve_font)
            page.set_content(html)
            page.evaluate("document.fonts.ready")
            yield page
        finally:
            browser.close()


def shoot(html: str, png: Path) -> list[str]:
    """Photograph the page as a 16-grey PNG; return the elements whose content overflows
    and the fonts that did not load."""
    with open_screen(html) as page:
        problems: list[str] = page.evaluate(_OVERFLOWING)
        problems += page.evaluate(_UNLOADED_FONTS)
        shot = page.screenshot()
    grey = Image.open(BytesIO(shot)).convert("L")
    # 16 evenly spaced levels: 0, 17, ... 255
    grey.point(lambda v: round(v / 17) * 17).save(png)
    return problems


def main(argv: list[str] | None = None) -> int:
    """Render each fixture to DIR/<stem>.png; 1 on any Liquid error or overflowing element."""
    parser = argparse.ArgumentParser(
        description="Render dashboard fixtures to 16-grey PNGs."
    )
    parser.add_argument("--template", type=Path, default=TEMPLATE)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("fixtures", type=Path, nargs="+")
    args = parser.parse_args(argv)
    failed = False
    pages: dict[Path, str] = {}
    # All are rendered before any is shot, so a template that fails to parse writes no picture.
    for fixture in args.fixtures:
        try:
            pages[fixture] = render(
                json.loads(fixture.read_text(encoding="utf-8")), args.template
            )
        except LiquidError as error:
            print(f"{fixture.name}: {error}", file=sys.stderr)
            failed = True
    args.out.mkdir(parents=True, exist_ok=True)
    for fixture, html in pages.items():
        for element in shoot(html, args.out / f"{fixture.stem}.png"):
            print(f"{fixture.name}: {element!r}", file=sys.stderr)
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
