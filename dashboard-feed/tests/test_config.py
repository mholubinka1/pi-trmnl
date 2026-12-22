import logging
import re
from pathlib import Path

import pytest
from conftest import VALID_CONFIG, StartFeed, no_server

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
        exit_code = main(["serve", "--config-file", str(config_file)], serve=no_server)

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


@pytest.mark.parametrize("out_of_range", ["25:00", "06:75"])
def test_feed_refuses_a_schedule_time_that_is_not_a_clock_time(
    out_of_range: str, start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a quoted schedule time past 23:59
    config = VALID_CONFIG.replace('sleep_end: "06:30"', f'sleep_end: "{out_of_range}"')

    # When the feed starts
    exit_code = start_feed(config)

    # Then it is refused as not a clock time
    assert exit_code == 1
    assert "schedule.sleep_end" in caplog.text
    assert "quoted clock time" in caplog.text


@pytest.mark.parametrize(
    ("mistake", "replace", "with_", "field"),
    [
        (
            "a key left over from the old template",
            "tfl:\n",
            "tfl:\n  user: someone\n",
            "tfl.user",
        ),
        ("a lower-case CRS code", "crs: PHJ", "crs: phj", "boards.0.crs"),
        (
            "a station with no directions",
            (
                "    directions:\n      - label: Northbound\n"
                "        destinations: [AAA, BBB]\n"
                "      - label: Southbound\n        destinations: [CCC]\n"
            ),
            "    directions: []\n",
            "boards.0.directions",
        ),
        (
            "a station with three directions",
            "        destinations: [CCC]\n",
            (
                "        destinations: [CCC]\n      - label: Eastbound\n"
                "        destinations: [DDD]\n"
            ),
            "boards.0.directions",
        ),
        (
            "a refresh of 0 seconds",
            "refresh_seconds: 60",
            "refresh_seconds: 0",
            "schedule.refresh_seconds",
        ),
        ("a forecast of no days", "days: 7", "days: 0", "weather.days"),
        ("a forecast of over a week", "days: 7", "days: 8", "weather.days"),
        (
            "no weather block",
            "weather:\n  postcode: ZZ1 1ZZ\n  days: 7\n",
            "",
            "weather",
        ),
        (
            "an unknown time zone",
            "timezone: Europe/London",
            "timezone: Mars/Olympus",
            "timezone",
        ),
        (
            "a time zone given as a number",
            "timezone: Europe/London",
            "timezone: 5",
            "timezone",
        ),
    ],
)
def test_feed_refuses_a_config_mistake_and_names_the_field(
    mistake: str,
    replace: str,
    with_: str,
    field: str,
    start_feed: StartFeed,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Given a config.yml with the mistake
    assert replace in VALID_CONFIG, mistake
    config = VALID_CONFIG.replace(replace, with_)

    # When the feed starts
    exit_code = start_feed(config)

    # Then it names the field and exits 1
    assert exit_code == 1
    assert f"{field}:" in caplog.text


def test_feed_refuses_a_config_that_is_not_utf8_text(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a config.yml holding bytes that are not UTF-8
    config_file = tmp_path / "config.yml"
    config_file.write_bytes(b"tfl:\n  app_key: \xff\n")

    # When the feed starts
    with pytest.raises(SystemExit) as exit_:
        main(["--config-file", str(config_file)])

    # Then it logs the file it could not read and exits 1
    assert exit_.value.code == 1
    assert str(config_file) in caplog.text


def test_feed_never_logs_a_secret_pasted_into_the_wrong_field(
    start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given an API key pasted into timezone by mistake
    config = VALID_CONFIG.replace(
        "timezone: Europe/London", "timezone: pasted-secret-key-0123456789"
    )

    # When the feed starts
    exit_code = start_feed(config)

    # Then it names the field but not the value, and exits 1
    assert exit_code == 1
    assert "timezone:" in caplog.text
    assert "pasted-secret-key-0123456789" not in caplog.text


def test_feed_loads_a_station_with_one_direction(
    start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a board with only its northbound direction
    config = VALID_CONFIG.replace(
        "      - label: Southbound\n        destinations: [CCC]\n", ""
    )

    # When the feed starts
    exit_code = start_feed(config)

    # Then it loads
    assert exit_code == 0, caplog.text


def test_feed_refuses_a_destination_listed_in_both_directions(
    start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a board whose two directions both list CCC, so one would always be empty
    config = VALID_CONFIG.replace(
        "destinations: [AAA, BBB]", "destinations: [AAA, CCC]"
    )

    # When the feed starts
    exit_code = start_feed(config)

    # Then it names the board and the rule, and exits 1
    assert exit_code == 1
    assert "boards.0: " in caplog.text
    assert "a destination may belong to only one direction" in caplog.text


def test_serve_passes_the_port_to_the_server_and_defaults_to_8080(
    tmp_path: Path,
) -> None:
    # Given a valid config.yml and a stub that records the port it is served on
    config_file = tmp_path / "config.yml"
    config_file.write_text(VALID_CONFIG, encoding="utf-8")
    ports: list[int] = []

    def record(_: object, port: int) -> None:
        ports.append(port)

    # When the feed starts with `serve --port 9000`, and with no port at all
    main(["serve", "--config-file", str(config_file), "--port", "9000"], serve=record)
    main(["--config-file", str(config_file)], serve=record)

    # Then the server got 9000, then the default 8080
    assert ports == [9000, 8080]


def test_ctrl_c_stops_the_server_cleanly(tmp_path: Path) -> None:
    # Given a running feed
    config_file = tmp_path / "config.yml"
    config_file.write_text(VALID_CONFIG, encoding="utf-8")

    def interrupted(*_: object) -> None:
        raise KeyboardInterrupt

    # When the operator presses Ctrl-C
    exit_code = main(["--config-file", str(config_file)], serve=interrupted)

    # Then the feed exits 0 without a traceback
    assert exit_code == 0


@pytest.mark.parametrize("malformed", ["QQQQQQQ", "ZZ1 1Z", "12345", "ZZ1 ZZZ"])
def test_feed_refuses_a_malformed_postcode_without_logging_it(
    malformed: str, start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a weather block whose postcode is not a UK postcode
    config = VALID_CONFIG.replace("postcode: ZZ1 1ZZ", f"postcode: {malformed}")

    # When the feed starts
    exit_code = start_feed(config)

    # Then it exits naming weather.postcode, and the log does not contain the value
    assert exit_code == 1
    assert "weather.postcode:" in caplog.text
    assert malformed not in caplog.text
    assert malformed.replace(" ", "") not in caplog.text.replace(" ", "")


def test_feed_refuses_a_weather_block_with_latitude_and_longitude_and_asks_for_postcode(
    start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a weather block from before the postcode, with latitude and longitude
    config = VALID_CONFIG.replace(
        "  postcode: ZZ1 1ZZ\n", "  latitude: 52.35\n  longitude: -1.23\n"
    )

    # When the feed starts
    exit_code = start_feed(config)

    # Then it exits with a message saying to use postcode
    assert exit_code == 1
    assert "weather:" in caplog.text
    assert "use postcode" in caplog.text


def stations(*directions: int) -> str:
    """A boards block of invented stations, each with this many directions."""
    blocks = []
    for letter, count in zip("ABCDEFGHIJ", directions):
        sides = [("Northbound", "AAA"), ("Southbound", "CCC")][:count]
        blocks.append(
            f"  - name: Station {letter}\n    crs: Q{letter}Z\n    directions:\n"
            + "".join(
                f"      - label: {label}\n        destinations: [{crs}]\n"
                for label, crs in sides
            )
        )
    return "boards:\n" + "".join(blocks)


def stops(buses: int, trams: int) -> str:
    """A bus_stops block of invented bus stops (490...) and tram stops (940...)."""
    ids = [f"49000000080{n}A" for n in range(buses)]
    ids += [f"940GZZPLAC{n:02}" for n in range(trams)]
    return "bus_stops:\n" + "".join(f"  - naptan_id: {i}\n" for i in ids)


def config_with(boards: str, bus_stops: str) -> str:
    """VALID_CONFIG with its boards and bus_stops blocks replaced."""
    config = re.sub(r"^boards:\n(?:  .*\n)*", boards, VALID_CONFIG, flags=re.MULTILINE)
    return re.sub(r"^bus_stops:\n(?:  .*\n)*", bus_stops, config, flags=re.MULTILINE)


def test_feed_refuses_more_cards_than_the_screen_holds(
    start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given four two-direction stations and a tram stop: 9 cards
    config = config_with(stations(2, 2, 2, 2), stops(buses=1, trams=1))

    # When the feed starts
    exit_code = start_feed(config)

    # Then it exits naming the count, the limit and what to drop
    assert exit_code == 1
    [message] = caplog.messages
    assert message.startswith("config: ")
    assert "9 cards" in message
    assert "the screen's 8" in message
    assert "drop a direction, station or tram stop" in message


def test_feed_refuses_more_bus_stops_than_the_screen_holds(
    start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given six bus stops and a tram stop, which is not counted as a bus stop
    config = config_with(stations(2), stops(buses=6, trams=1))

    # When the feed starts
    exit_code = start_feed(config)

    # Then it exits naming the count, the limit and what to drop
    assert exit_code == 1
    [message] = caplog.messages
    assert message.startswith("bus_stops: ")
    assert "6 bus stops" in message
    assert "the screen's 5" in message
    assert "drop a bus stop" in message


def test_feed_starts_on_a_config_that_fills_the_screen_exactly(
    start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given three one-direction stations, two two-direction stations and a tram
    # stop (8 cards), and five bus stops
    config = config_with(stations(1, 1, 1, 2, 2), stops(buses=5, trams=1))

    # When the feed starts
    with caplog.at_level(logging.INFO):
        exit_code = start_feed(config)

    # Then settings load with no error
    assert exit_code == 0
    assert "Loaded settings" in caplog.text


@pytest.mark.parametrize(
    "url",
    [
        "http://owner:test-bin-password@bins.test:8090/collections.json",
        "http://owner@bins.test:8090/collections.json",
        "ftp://bins.test/collections.json",
        "bins.test:8090/collections.json",
    ],
)
def test_a_bin_reminder_url_with_a_login_or_no_web_address_is_refused(
    url: str, start_feed: StartFeed, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a config whose bins.url holds a login, or is no http(s) URL
    config = VALID_CONFIG + f"bins:\n  url: {url}\n"

    # When the feed starts
    exit_code = start_feed(config)

    # Then it refuses, naming the field and never showing the URL
    assert exit_code == 1
    assert "bins.url: " in caplog.text
    assert "bins.test" not in caplog.text
