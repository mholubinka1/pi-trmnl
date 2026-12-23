import copy
import json
import sys
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest

# Before any import of the app: on an older Python its newer syntax fails to parse, which
# would hide the real cause behind a SyntaxError.
_PIN = Path(__file__).parents[1] / ".python-version"
if not _PIN.is_file():
    pytest.exit(
        f"{_PIN.name} is missing: it pins the Python CI and uv use",
        returncode=pytest.ExitCode.USAGE_ERROR,
    )
_RUNNING = f"{sys.version_info.major}.{sys.version_info.minor}"
_PINNED = _PIN.read_text(encoding="utf-8").strip()
if _RUNNING != _PINNED:
    pytest.exit(
        f"the suite runs on Python {_RUNNING}, but .python-version pins {_PINNED}",
        returncode=pytest.ExitCode.USAGE_ERROR,
    )

import httpx

from dashboard_feed.__main__ import main

VALID_CONFIG = """\
tfl:
  app_key: test-tfl-key
rail:
  api_key: test-rail-key
schedule:
  sleep_start: "00:30"
  sleep_end: "06:30"
  refresh_seconds: 60
boards:
  - name: Placeholder Junction
    crs: PHJ
    directions:
      - label: Northbound
        destinations: [AAA, BBB]
      - label: Southbound
        destinations: [CCC]
bus_stops:
  - naptan_id: 490000000001A
  - naptan_id: 940GZZPLACEH
weather:
  postcode: ZZ1 1ZZ
  days: 7
timezone: Europe/London
"""


def no_server(*_: object) -> None:
    """Stand in for the HTTP server, so starting the feed returns once settings load."""


StartFeed = Callable[[str], int | str | None]


@pytest.fixture
def start_feed(tmp_path: Path) -> StartFeed:
    """Start the feed on a config.yml holding the given text; return its exit code."""

    def start(config_text: str) -> int | str | None:
        config_file = tmp_path / "config.yml"
        config_file.write_text(config_text, encoding="utf-8")
        try:
            return main(["--config-file", str(config_file)], serve=no_server)
        except SystemExit as exit_:
            return exit_.code

    return start


# Invented StopPoints in the shape of NaPTAN's national rail file (ATCO area 910):
# Alder Park ZZB, Alder Green ZZA (two entries), Cedar Vale ZZC (inactive), Elm Road
# ZZD with Elm Road Low Level ZZF on the same StopPoint, and Birch Lane ZZG whose
# latitude is not a number.
NAPTAN_EXCERPT = (
    Path(__file__).parent / "fixtures" / "naptan" / "naptan-910-excerpt.xml"
)


def recorded_naptan(request: httpx.Request) -> httpx.Response:
    """Serve the national rail stops as naptan.api.dft.gov.uk does."""
    if (
        request.url.host != "naptan.api.dft.gov.uk"
        or request.url.path != "/v1/access-nodes"
        or request.url.params.get("atcoAreaCodes") != "910"
        or request.url.params.get("dataFormat") != "xml"
    ):
        return httpx.Response(404)
    return httpx.Response(200, content=NAPTAN_EXCERPT.read_bytes())


DASHBOARD_FIXTURES = Path(__file__).parent / "fixtures" / "dashboard"


def fixture(name: str) -> dict[str, Any]:
    """The dashboard document in the named screen fixture."""
    document: dict[str, Any] = json.loads(
        (DASHBOARD_FIXTURES / f"{name}.json").read_text(encoding="utf-8")
    )
    return document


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


def overnight(document: dict[str, Any]) -> dict[str, Any]:
    """The fixture's screen as it is at 01:59 the same day: the Overnight now under way
    is the only part of the day left."""
    document = copy.deepcopy(document)
    document["generated_at"] = "2026-12-11T01:59:12+00:00"
    part = document["weather"]["parts"][-1]
    part["start"] = "2026-12-11T00:00:00+00:00"
    part["end"] = "2026-12-11T06:00:00+00:00"
    document["weather"]["parts"] = [part]
    return document


def screen_text(html: str) -> str:
    """The rendered screen's visible text, as one line."""
    parser = _Text()
    parser.feed(html)
    return " ".join(parser.parts)
