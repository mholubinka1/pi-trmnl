"""The screen's fonts, served by the feed for Terminus's renderer to load."""

import re
import socket
import struct
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path

import httpx
import pytest
import yaml
from conftest import VALID_CONFIG

from dashboard_feed import feed as feed_module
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


FEED = "http://dashboard-feed:8080"
STYLESHEET = re.compile(
    r'<link rel="stylesheet" href="http://dashboard-feed:8080(/fonts/[^"]+)">'
)
FONT_URL = re.compile(r'url\("http://dashboard-feed:8080(/fonts/[^"]+)"\)')
TEMPLATE = files("dashboard_feed") / "templates" / "dashboard.liquid"
SANITIZER_KEEPS = (
    Path(__file__).parent / "fixtures" / "terminus" / "sanitize-css-properties.txt"
)


def test_every_font_the_template_loads_is_one_the_feed_serves() -> None:
    # Given the screen template as it ships in the image
    template = TEMPLATE.read_text(encoding="utf-8")

    # When the stylesheet it links is fetched from the feed, and its @font-face rules read
    [stylesheet] = STYLESHEET.findall(template)
    with feed_over_http() as client:
        css = client.get(stylesheet)
        paths = set(FONT_URL.findall(css.text))

        # Then the stylesheet is CSS any page may load, and its fonts are the rail
        # font's two weights and Railway, each served by the feed
        assert css.status_code == 200
        assert css.headers["Content-Type"].startswith("text/css")
        assert css.headers["Access-Control-Allow-Origin"] == "*"
        assert {path.rsplit("/", 1)[1] for path in paths} == {
            "britrln_.ttf",
            "britrdn_.ttf",
            "Railway.otf",
        }
        assert all(client.get(path).status_code == 200 for path in paths)


def test_the_templates_inline_css_survives_terminuss_sanitizer() -> None:
    # Given the CSS properties Terminus's HTML sanitizer keeps
    keeps = {
        line.strip()
        for line in SANITIZER_KEEPS.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }

    # When the template's inline <style> declarations are read
    template = TEMPLATE.read_text(encoding="utf-8")
    [style] = re.findall(r"<style>(.*?)</style>", template, flags=re.DOTALL)
    declarations = re.findall(r"\{([^{}]*)\}", style)
    properties = {
        part.split(":", 1)[0].strip()
        for block in declarations
        for part in block.split(";")
        if ":" in part
    }

    # Then every property is one the sanitizer keeps, so Terminus renders what CI does
    assert properties
    assert properties - keeps == set()


def test_the_feed_holds_a_screens_settle_request_then_answers_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given the feed is running, holding settle requests for a moment
    monkeypatch.setattr(feed_module, "SETTLE_SECONDS", 0.3)
    with feed_over_http() as client:
        # When the screen asks it to hold a request while its fonts are drawn
        started = time.monotonic()
        response = client.get("/fonts/settle")
        held = time.monotonic() - started

    # Then the feed answers with nothing, uncached, once the moment has passed, so a
    # screen whose fonts never arrive is still photographed
    assert response.status_code == 204
    assert held >= 0.3
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Access-Control-Allow-Origin"] == "*"


def test_a_settle_request_the_screen_cancels_leaves_no_error(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    # Given the feed is running, holding settle requests for a moment
    monkeypatch.setattr(feed_module, "SETTLE_SECONDS", 0.3)
    with feed_over_http() as client:
        host, port = client.base_url.host, client.base_url.port
        assert port is not None

        # When the screen cancels its settle request once its fonts are drawn
        with socket.create_connection((host, port)) as connection:
            connection.sendall(b"GET /fonts/settle HTTP/1.1\r\nHost: feed\r\n\r\n")
            # Closing with linger 0 resets the connection, as a cancelled fetch does
            connection.setsockopt(
                socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)
            )
        time.sleep(0.6)

        # Then the feed carries on answering, and reports no error
        assert client.get("/health").status_code == 200
    assert "Traceback" not in capfd.readouterr().err
