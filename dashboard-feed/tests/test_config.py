import logging
from pathlib import Path

import pytest
from conftest import VALID_CONFIG, StartFeed

from dashboard_feed.__main__ import main


def test_feed_starts_with_a_valid_config(
    start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a valid config.yml
    # When the feed starts with --config-file
    with caplog.at_level(logging.INFO):
        exit_code = start_feed(VALID_CONFIG)

    # Then settings load with no error
    assert exit_code == 0
    assert "Loaded settings" in caplog.text


def test_feed_refuses_to_start_and_names_a_missing_tfl_app_key(
    start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a config with a missing tfl.app_key
    config = VALID_CONFIG.replace("tfl:\n  app_key: test-tfl-key\n", "tfl: {}\n")

    # When the feed starts
    exit_code = start_feed(config)

    # Then it logs the field name and exits non-zero
    assert exit_code != 0
    assert "tfl.app_key" in caplog.text


@pytest.mark.parametrize("unquoted", ["06:30", "22:00"])
def test_feed_refuses_an_unquoted_schedule_time_and_asks_for_a_quoted_one(
    unquoted: str, start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a schedule time written unquoted: YAML 1.1 reads 06:30 as text but 22:00 as
    # the base-60 number 1320, so every time must be quoted
    config = VALID_CONFIG.replace('sleep_end: "06:30"', f"sleep_end: {unquoted}")

    # When the feed starts
    exit_code = start_feed(config)

    # Then validation fails with a message asking for a quoted string
    assert exit_code != 0
    assert "schedule.sleep_end" in caplog.text
    assert "quoted" in caplog.text


def test_feed_starts_with_the_placeholder_config_template(
    start_feed: StartFeed,
) -> None:
    # Given config.yml.template, copied as-is to config.yml
    template = Path(__file__).parents[2] / "config.yml.template"

    # When the feed starts
    exit_code = start_feed(template.read_text(encoding="utf-8"))

    # Then the template's placeholders pass validation, so it stays in step with the schema
    assert exit_code == 0


def test_feed_refuses_to_start_when_the_config_file_is_missing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Given no config.yml where --config-file points
    missing = tmp_path / "config.yml"

    # When the feed starts
    with pytest.raises(SystemExit) as exit_:
        main(["--config-file", str(missing)])

    # Then it logs the file it could not read and exits 1
    assert exit_.value.code == 1
    assert str(missing) in caplog.text


def test_feed_refuses_to_start_when_the_config_is_not_valid_yaml(
    start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a config.yml that is not valid YAML
    # When the feed starts
    exit_code = start_feed("tfl: [\n")

    # Then it logs the file it could not read and exits 1
    assert exit_code == 1
    assert "config.yml" in caplog.text


def test_feed_starts_when_config_file_follows_the_serve_command(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a valid config.yml
    config_file = tmp_path / "config.yml"
    config_file.write_text(VALID_CONFIG, encoding="utf-8")

    # When the feed starts as `dashboard-feed serve --config-file <path>`
    with caplog.at_level(logging.INFO):
        exit_code = main(["serve", "--config-file", str(config_file)])

    # Then settings load with no error
    assert exit_code == 0
    assert "Loaded settings" in caplog.text


def test_feed_refuses_an_empty_config_and_says_so(
    start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given an empty config.yml
    # When the feed starts
    exit_code = start_feed("")

    # Then it says the config itself is wrong and exits 1
    assert exit_code == 1
    assert "config: " in caplog.text


def test_feed_refuses_a_key_given_twice(
    start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a config.yml whose timezone is given twice, so one would silently win
    # When the feed starts
    exit_code = start_feed(VALID_CONFIG + "timezone: UTC\n")

    # Then it names the repeated key and exits 1
    assert exit_code == 1
    assert "timezone" in caplog.text
