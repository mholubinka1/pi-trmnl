"""The screen's fonts, served by the feed for Terminus's renderer to load."""

import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path

import httpx
import pytest
import yaml
from conftest import VALID_CONFIG

from dashboard_feed.clock import SystemClock
from dashboard_feed.config import Settings
from dashboard_feed.feed import Feed, make_server

FONTS = Path(__file__).parents[1] / "src" / "dashboard_feed" / "fonts"


@contextmanager
def feed_over_http() -> Iterator[httpx.Client]:
    """The feed served on a free local port, and a client for it."""
    settings = Settings.model_validate(yaml.safe_load(VALID_CONFIG))
    with Feed(settings, SystemClock()) as feed:
        server = make_server(feed, "127.0.0.1", 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            host, port = server.server_address[:2]
            with httpx.Client(base_url=f"http://{host!s}:{port}") as client:
                yield client
        finally:
            server.shutdown()
            server.server_close()


@pytest.mark.parametrize(
    ("name", "content_type"),
    [
        ("britrln_.ttf", "font/ttf"),
        ("britrdn_.ttf", "font/ttf"),
        ("Railway.otf", "font/otf"),
    ],
)
def test_the_renderer_can_load_each_screen_font_from_the_feed(
    name: str, content_type: str
) -> None:
    # Given the feed is running
    with feed_over_http() as client:
        # When the renderer asks for a screen font
        response = client.get(f"/fonts/{name}")

    # Then it gets the file unchanged, typed as a font, and any page may use it
    assert response.status_code == 200
    assert response.content == (FONTS / name).read_bytes()
    assert response.headers["Content-Type"] == content_type
    assert response.headers["Access-Control-Allow-Origin"] == "*"


@pytest.mark.parametrize(
    "path",
    [
        "/fonts/NOTICE.md",
        "/fonts/missing.ttf",
        "/fonts/../config.py",
        "/fonts/%2e%2e/config.py",
        "/fonts/",
    ],
)
def test_nothing_but_the_screen_fonts_is_served_from_the_fonts_folder(
    path: str,
) -> None:
    # Given the feed is running
    with feed_over_http() as client:
        # When something other than a screen font is asked for under /fonts/
        response = client.get(path)

    # Then it is not found
    assert response.status_code == 404


FONT_URL = re.compile(r'url\("http://dashboard-feed:8080(/fonts/[^"]+)"\)')


def test_every_font_the_template_loads_is_one_the_feed_serves() -> None:
    # Given the screen template as it ships in the image
    template = (files("dashboard_feed") / "templates" / "dashboard.liquid").read_text(
        encoding="utf-8"
    )

    # When its @font-face rules are read
    paths = set(FONT_URL.findall(template))

    # Then they load the rail font's two weights and Railway, each from the feed
    assert {path.rsplit("/", 1)[1] for path in paths} == {
        "britrln_.ttf",
        "britrdn_.ttf",
        "Railway.otf",
    }
    with feed_over_http() as client:
        assert all(client.get(path).status_code == 200 for path in paths)
