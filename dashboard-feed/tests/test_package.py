import logging

import pytest
from conftest import VALID_CONFIG, StartFeed

import dashboard_feed


def test_dashboard_feed_reports_its_installed_version() -> None:
    assert dashboard_feed.__version__ == "0.1.0"


def test_dashboard_feed_logs_its_version_when_it_starts(
    start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        start_feed(VALID_CONFIG)

    assert "dashboard-feed 0.1.0" in caplog.text
