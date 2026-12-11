import logging

import pytest

import dashboard_feed
from dashboard_feed.__main__ import main


def test_dashboard_feed_reports_its_installed_version() -> None:
    assert dashboard_feed.__version__ == "0.1.0"


def test_dashboard_feed_logs_its_version_when_it_starts(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO):
        main()

    assert "dashboard-feed 0.1.0" in caplog.text
