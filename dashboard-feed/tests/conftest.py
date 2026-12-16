from collections.abc import Callable
from pathlib import Path

import pytest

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
  latitude: 51.5
  longitude: -0.12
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
