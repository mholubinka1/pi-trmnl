import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
import yaml
from conftest import VALID_CONFIG, StartFeed, recorded_naptan

from dashboard_feed import __main__
from dashboard_feed.__main__ import main
from dashboard_feed.config import get_settings
from dashboard_feed.setup import SetupCancelled

POSTCODES_FIXTURES = Path(__file__).parent / "fixtures" / "postcodes-io"
RAIL_FIXTURES = Path(__file__).parent / "fixtures" / "rail"

KEYS_ONLY = """\
tfl:
    app_key: test-tfl-key
rail:
    api_key: test-rail-key
"""


class ScriptedConsole:
    """Replays the user's answers in order and records every line setup prints.
    Running out of answers is the end of input."""

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.questions: list[str] = []
        self.lines: list[str] = []

    def ask(self, prompt: str) -> str:
        self.questions.append(prompt)
        if not self.answers:
            raise SetupCancelled
        return self.answers.pop(0)

    def say(self, line: str) -> None:
        self.lines.append(line)

    @property
    def output(self) -> str:
        return "\n".join(self.lines)


def postcodes_io(request: httpx.Request) -> httpx.Response:
    """Serve postcodes.io: ZZ1 1ZZ, with no rail station near it, and ZZ2 2ZZ, beside
    the NaPTAN fixture's stations, are known; anything else is not found."""
    if request.url.host != "api.postcodes.io":
        return httpx.Response(404)
    asked = "".join(request.url.path.removeprefix("/postcodes/").split()).upper()
    if asked in {"ZZ11ZZ", "ZZ22ZZ"}:
        fixture = f"{asked[:3]}-{asked[3:]}.json"
        return httpx.Response(200, content=(POSTCODES_FIXTURES / fixture).read_bytes())
    return httpx.Response(404, json={"status": 404, "error": "Postcode not found"})


def rail_data_marketplace(request: httpx.Request) -> httpx.Response:
    """Serve departure boards to the test rail key: ZZA's from its fixture, any
    other station's empty."""
    if request.headers.get("x-apikey") != "test-rail-key":
        return httpx.Response(401)
    crs = request.url.path.rsplit("/", 1)[-1]
    board = RAIL_FIXTURES / f"board-{crs}.json"
    if board.exists():
        return httpx.Response(200, content=board.read_bytes())
    return httpx.Response(
        200, content=(RAIL_FIXTURES / "board-empty.json").read_bytes()
    )


def upstream_services(request: httpx.Request) -> httpx.Response:
    """Serve postcodes.io, NaPTAN and Rail Data Marketplace."""
    if request.url.host == "naptan.api.dft.gov.uk":
        return recorded_naptan(request)
    if request.url.host == "api1.raildata.org.uk":
        return rail_data_marketplace(request)
    return postcodes_io(request)


def run_setup(
    config_file: Path,
    console: ScriptedConsole,
    upstream: Callable[[httpx.Request], httpx.Response] = upstream_services,
) -> int:
    return main(
        ["setup", "--config-file", str(config_file)],
        transport=httpx.MockTransport(upstream),
        console=console,
    )


def test_setup_writes_a_complete_config_from_the_keys_and_a_known_postcode(
    tmp_path: Path,
) -> None:
    # Given a config.yml holding only real-looking TfL and rail keys
    config_file = tmp_path / "config.yml"
    config_file.write_text(KEYS_ONLY, encoding="utf-8")

    # When the user runs setup and enters a known postcode
    console = ScriptedConsole("zz11zz")
    exit_code = run_setup(config_file, console)

    # Then config.yml is a valid config with the keys unchanged, postcodes.io's
    # form of the postcode, 5 days, the default schedule, Europe/London and no
    # stations or stops
    assert exit_code == 0
    written = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    assert written == {
        "tfl": {"app_key": "test-tfl-key"},
        "rail": {"api_key": "test-rail-key"},
        "schedule": {
            "sleep_start": "00:30",
            "sleep_end": "06:30",
            "refresh_seconds": 60,
        },
        "boards": [],
        "bus_stops": [],
        "weather": {"postcode": "ZZ1 1ZZ", "days": 5},
        "timezone": "Europe/London",
    }
    # and setup says where it wrote, and that bus and tram stops are still to add
    assert str(config_file) in console.lines[-1]
    assert "stops" in console.lines[-1]
    assert "stations" in console.lines[-1]


def test_setup_without_a_config_file_says_to_copy_the_template_and_asks_nothing(
    tmp_path: Path,
) -> None:
    # Given no config.yml
    config_file = tmp_path / "config.yml"
    console = ScriptedConsole("ZZ1 1ZZ")

    # When the user runs setup
    exit_code = run_setup(config_file, console)

    # Then it exits non-zero saying to copy the template and fill in the keys,
    # and asks nothing
    assert exit_code != 0
    assert "config.yml.template" in console.output
    assert "keys" in console.output
    assert console.questions == []
    assert not config_file.exists()


@pytest.mark.parametrize(
    ("config_text", "key"),
    [
        (
            KEYS_ONLY.replace(
                "test-rail-key",
                "<your-rail-data-marketplace-consumer-key>",
            ),
            "rail.api_key",
        ),
        (
            KEYS_ONLY.replace("test-tfl-key", "<your-tfl-app-key>"),
            "tfl.app_key",
        ),
        ("tfl:\n    app_key: test-tfl-key\n", "rail.api_key"),
        (KEYS_ONLY.replace("test-rail-key", '" "'), "rail.api_key"),
        ("tfl: test-tfl-key\nrail:\n    api_key: test-rail-key\n", "tfl.app_key"),
        ("", "tfl.app_key"),
        ("- test-tfl-key\n", "tfl.app_key"),
    ],
    ids=[
        "rail placeholder",
        "tfl placeholder",
        "rail missing",
        "rail blank",
        "tfl not a mapping",
        "empty file",
        "not a mapping",
    ],
)
def test_setup_with_a_key_not_filled_in_names_it_and_asks_nothing(
    tmp_path: Path, config_text: str, key: str
) -> None:
    # Given a config.yml whose key is still the template placeholder, or absent
    config_file = tmp_path / "config.yml"
    config_file.write_text(config_text, encoding="utf-8")
    console = ScriptedConsole("ZZ1 1ZZ")

    # When the user runs setup
    exit_code = run_setup(config_file, console)

    # Then it exits non-zero naming the key, asks nothing and changes nothing
    assert exit_code != 0
    assert key in console.output
    assert console.questions == []
    assert config_file.read_text(encoding="utf-8") == config_text


def keys_only_config(tmp_path: Path) -> Path:
    config_file = tmp_path / "config.yml"
    config_file.write_text(KEYS_ONLY, encoding="utf-8")
    return config_file


def test_setup_asks_again_after_a_malformed_postcode(tmp_path: Path) -> None:
    # Given a keys-only config.yml
    config_file = keys_only_config(tmp_path)
    # When the user enters a malformed postcode, then a known one
    console = ScriptedConsole("not a postcode", "ZZ1 1ZZ")
    exit_code = run_setup(config_file, console)

    # Then setup says the first was not a valid postcode and continues with the second
    assert exit_code == 0
    assert len(console.questions) == 2
    assert "not a valid postcode" in console.output
    assert get_settings(config_file).weather.postcode == "ZZ1 1ZZ"


def test_setup_asks_again_when_postcodes_io_does_not_know_the_postcode(
    tmp_path: Path,
) -> None:
    # Given a keys-only config.yml, and postcodes.io answers 404 for ZZ9 9ZZ
    config_file = keys_only_config(tmp_path)
    # When the user enters ZZ9 9ZZ, then a known postcode
    console = ScriptedConsole("ZZ9 9ZZ", "ZZ1 1ZZ")
    exit_code = run_setup(config_file, console)

    # Then setup says the first was not found and continues with the second
    assert exit_code == 0
    assert len(console.questions) == 2
    assert "not found" in console.output
    assert get_settings(config_file).weather.postcode == "ZZ1 1ZZ"


def test_setup_stops_naming_postcodes_io_when_it_fails(tmp_path: Path) -> None:
    # Given a keys-only config.yml, and postcodes.io fails with 503
    config_file = keys_only_config(tmp_path)
    console = ScriptedConsole("ZZ1 1ZZ")

    # When the user enters a postcode
    exit_code = run_setup(config_file, console, lambda _: httpx.Response(503))

    # Then setup exits non-zero naming postcodes.io and the reason, and
    # config.yml is unchanged
    assert exit_code != 0
    assert "postcodes.io" in console.output
    assert "503" in console.output
    assert "nothing written" in console.output
    assert config_file.read_text(encoding="utf-8") == KEYS_ONLY


def test_setup_backs_up_an_existing_config_before_replacing_it(tmp_path: Path) -> None:
    # Given a complete existing config.yml, comments and all
    previous = "# My stations\n" + VALID_CONFIG
    config_file = tmp_path / "config.yml"
    config_file.write_bytes(previous.encode("utf-8"))

    # When setup finishes
    exit_code = run_setup(config_file, ScriptedConsole("ZZ1 1ZZ"))

    # Then config.yml.bak holds the previous file byte for byte and config.yml
    # holds the new config
    assert exit_code == 0
    assert (tmp_path / "config.yml.bak").read_bytes() == previous.encode("utf-8")
    settings = get_settings(config_file)
    assert settings.boards == []
    assert settings.tfl.app_key.get_secret_value() == "test-tfl-key"


def test_setup_cancelled_at_the_end_of_input_writes_nothing(tmp_path: Path) -> None:
    # Given setup is part way through
    config_file = keys_only_config(tmp_path)
    console = ScriptedConsole("not a postcode")

    # When input ends
    exit_code = run_setup(config_file, console)

    # Then it says it was cancelled, exits non-zero and leaves config.yml unchanged
    # with no config.yml.bak
    assert exit_code != 0
    assert console.lines[-1] == "Setup cancelled; nothing written"
    assert config_file.read_text(encoding="utf-8") == KEYS_ONLY
    assert not (tmp_path / "config.yml.bak").exists()


@pytest.mark.parametrize("interruption", [EOFError, KeyboardInterrupt])
def test_setup_cancelled_at_the_terminal_writes_nothing(
    tmp_path: Path,
    interruption: type[BaseException],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Given setup is asking for the postcode in a terminal
    config_file = keys_only_config(tmp_path)

    def interrupted(_: str) -> str:
        raise interruption

    monkeypatch.setattr("builtins.input", interrupted)

    # When the user presses Ctrl-D or Ctrl-C
    exit_code = main(
        ["setup", "--config-file", str(config_file)],
        transport=httpx.MockTransport(upstream_services),
    )

    # Then it says it was cancelled, exits non-zero and writes nothing
    assert exit_code != 0
    assert "Setup cancelled; nothing written" in capsys.readouterr().out
    assert config_file.read_text(encoding="utf-8") == KEYS_ONLY
    assert not (tmp_path / "config.yml.bak").exists()


def test_setup_without_config_file_uses_config_yml_at_the_checkout_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given the checkout's config.yml, stood in for by a keys-only file so the
    # test never touches a real one
    checkout_root = Path(__file__).resolve().parents[2]
    assert __main__._REPO_CONFIG == checkout_root / "config.yml"
    config_file = keys_only_config(tmp_path)
    monkeypatch.setattr(__main__, "_REPO_CONFIG", config_file)

    # When setup is run with no --config-file
    exit_code = main(
        ["setup"],
        transport=httpx.MockTransport(upstream_services),
        console=ScriptedConsole("ZZ1 1ZZ"),
    )

    # Then it writes that file
    assert exit_code == 0
    assert get_settings(config_file).weather.postcode == "ZZ1 1ZZ"


def test_the_feed_starts_on_the_config_setup_writes(
    tmp_path: Path, start_feed: StartFeed
) -> None:
    # Given the config.yml setup wrote
    config_file = keys_only_config(tmp_path)
    assert run_setup(config_file, ScriptedConsole("ZZ1 1ZZ")) == 0

    # When the feed starts on it
    exit_code = start_feed(config_file.read_text(encoding="utf-8"))

    # Then it loads without error
    assert exit_code == 0


def test_setup_on_the_template_as_is_says_to_fill_in_the_keys(tmp_path: Path) -> None:
    # Given config.yml.template, copied as-is to config.yml
    template = Path(__file__).parents[2] / "config.yml.template"
    config_file = tmp_path / "config.yml"
    config_file.write_bytes(template.read_bytes())
    console = ScriptedConsole("ZZ1 1ZZ")

    # When the user runs setup
    exit_code = run_setup(config_file, console)

    # Then it names the first key still to fill in, so the template stays in step
    # with what setup reads
    assert exit_code != 0
    assert "tfl.app_key" in console.output
    assert console.questions == []


def test_setup_interrupted_during_the_postcode_lookup_writes_nothing(
    tmp_path: Path,
) -> None:
    # Given a keys-only config.yml, and Ctrl-C arrives while postcodes.io is asked
    config_file = keys_only_config(tmp_path)

    def interrupted(_: httpx.Request) -> httpx.Response:
        raise KeyboardInterrupt

    console = ScriptedConsole("ZZ1 1ZZ")

    # When the user enters a postcode
    exit_code = run_setup(config_file, console, interrupted)

    # Then setup says it was cancelled, exits non-zero and writes nothing
    assert exit_code != 0
    assert "Setup cancelled; nothing written" in console.output
    assert config_file.read_text(encoding="utf-8") == KEYS_ONLY
    assert not config_file.with_name("config.yml.bak").exists()


def test_setup_keeps_the_permissions_of_the_config_file(tmp_path: Path) -> None:
    # Given a keys-only config.yml with mode 0640, which a fresh temp file lacks
    config_file = keys_only_config(tmp_path)
    config_file.chmod(0o640)

    # When the user runs setup
    exit_code = run_setup(config_file, ScriptedConsole("ZZ1 1ZZ"))

    # Then config.yml and its backup keep that mode
    assert exit_code == 0
    assert config_file.stat().st_mode & 0o777 == 0o640
    assert config_file.with_name("config.yml.bak").stat().st_mode & 0o777 == 0o640


def test_setup_writes_only_the_two_keys_from_the_key_sections(tmp_path: Path) -> None:
    # Given a keys-only config.yml with an extra field under tfl
    config_file = tmp_path / "config.yml"
    config_file.write_text(
        KEYS_ONLY.replace(
            "    app_key: test-tfl-key\n", "    app_key: test-tfl-key\n    note: x\n"
        ),
        encoding="utf-8",
    )

    # When the user runs setup
    exit_code = run_setup(config_file, ScriptedConsole("ZZ1 1ZZ"))

    # Then it succeeds and the written tfl block holds only the app key
    assert exit_code == 0
    written = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    assert written["tfl"] == {"app_key": "test-tfl-key"}


def test_setup_writes_through_a_symlinked_config(tmp_path: Path) -> None:
    # Given config.yml is a symlink to a keys-only file kept elsewhere
    dotfiles = tmp_path / "dotfiles"
    dotfiles.mkdir()
    target = keys_only_config(dotfiles)
    link = tmp_path / "config.yml"
    link.symlink_to(target)

    # When setup finishes
    exit_code = run_setup(link, ScriptedConsole("ZZ1 1ZZ"))

    # Then the link still points at the file, which holds the new config
    assert exit_code == 0
    assert link.is_symlink()
    assert get_settings(target).weather.postcode == "ZZ1 1ZZ"


def test_setup_uses_a_config_file_given_before_the_command(tmp_path: Path) -> None:
    # Given a keys-only config.yml named by --config-file before "setup"
    config_file = keys_only_config(tmp_path)

    # When setup finishes
    exit_code = main(
        ["--config-file", str(config_file), "setup"],
        transport=httpx.MockTransport(upstream_services),
        console=ScriptedConsole("ZZ1 1ZZ"),
    )

    # Then that file holds the new config
    assert exit_code == 0
    assert get_settings(config_file).weather.postcode == "ZZ1 1ZZ"


def test_setup_names_the_backup_it_made_beside_a_custom_config_file(
    tmp_path: Path,
) -> None:
    # Given a keys-only config file with a name of the user's choosing
    config_file = tmp_path / "home.yml"
    config_file.write_text(KEYS_ONLY, encoding="utf-8")
    console = ScriptedConsole("ZZ1 1ZZ")

    # When setup finishes
    assert run_setup(config_file, console) == 0

    # Then it names the backup it actually made
    assert (tmp_path / "home.yml.bak").exists()
    assert str(tmp_path / "home.yml.bak") in console.lines[-1]


def listed(console: ScriptedConsole) -> list[str]:
    """The numbered lines setup printed, without their numbers."""
    return [
        line.split(".", 1)[1].split()
        for line in console.lines
        if line.lstrip().split(".", 1)[0].isdigit()
    ]


def test_setup_lists_the_active_rail_stations_within_1_5_km_nearest_first(
    tmp_path: Path,
) -> None:
    # Given NaPTAN has three active stations within 1.5 km of the home postcode,
    # one inactive station within 1.5 km, one active station further away, and one
    # whose latitude is not a number; Alder Green has two entries for one CRS
    config_file = keys_only_config(tmp_path)

    # When the user enters the postcode and setup lists the stations
    console = ScriptedConsole("ZZ2 2ZZ")
    run_setup(config_file, console)

    # Then only the three are shown, nearest first, each with its distance in metres,
    # and Alder Green once, at its nearer entry's distance
    assert listed(console) == [
        ["Alder", "Green", "(ZZA)", "124", "m"],
        ["Alder", "Park", "(ZZB)", "203", "m"],
        ["Hazel", "Cross", "(ZZH)", "991", "m"],
    ]


def test_setup_lists_only_stations_whose_crs_is_three_upper_case_letters(
    tmp_path: Path,
) -> None:
    # Given two active stations near the home postcode, one with a CRS of three
    # upper-case letters and one with the lower-case "abc"
    config_file = keys_only_config(tmp_path)
    naptan = naptan_of(("ZZQ", "Elm", 53.0025, 2.002), ("abc", "Fir", 53.0026, 2.002))

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "naptan.api.dft.gov.uk":
            return httpx.Response(200, content=naptan)
        return upstream_services(request)

    # When the user enters the postcode and runs out of answers
    console = ScriptedConsole("ZZ2 2ZZ")
    run_setup(config_file, console, upstream)

    # Then only the valid CRS is listed
    assert listed(console) == [["Elm", "(ZZQ)", "0", "m"]]


def test_setup_says_it_is_downloading_naptan_before_it_starts(tmp_path: Path) -> None:
    # Given setup is about to download NaPTAN
    config_file = keys_only_config(tmp_path)
    console = ScriptedConsole("ZZ2 2ZZ")
    said_before_download: list[str] = []

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "naptan.api.dft.gov.uk":
            said_before_download.extend(console.lines)
        return upstream_services(request)

    # When it starts
    run_setup(config_file, console, upstream)

    # Then it has printed a progress line first
    assert "NaPTAN" in said_before_download[-1]


def test_setup_shows_each_destination_on_a_picked_stations_board_once_with_its_count(
    tmp_path: Path,
) -> None:
    # Given a picked station whose board has trains to three destinations, two of
    # them to Northgate Central
    config_file = keys_only_config(tmp_path)
    console = ScriptedConsole("ZZ2 2ZZ", "1", "")

    # When setup shows them
    run_setup(config_file, console)

    # Then each destination appears once with its count of trains
    destinations = listed(console)[3:]
    assert sorted(destinations) == [
        ["Northgate", "Central", "(NTH)", "x2"],
        ["Southmoor", "(SMR)", "x1"],
        ["Westerton", "(WTN)", "x1"],
    ]


def written_boards(config_file: Path) -> list[dict[str, object]]:
    return yaml.safe_load(config_file.read_text(encoding="utf-8"))["boards"]


def test_setup_writes_a_board_with_default_labels_towards_each_directions_first(
    tmp_path: Path,
) -> None:
    # Given a picked station whose board lists Northgate Central, Westerton and
    # Southmoor
    config_file = keys_only_config(tmp_path)

    # When the user puts Northgate Central and Southmoor in A and Westerton in B,
    # and accepts the default labels
    console = ScriptedConsole("ZZ2 2ZZ", "1", "1,3", "2", "", "", "")
    exit_code = run_setup(config_file, console)

    # Then the board has directions towards the first destination of each, with
    # those CRS codes
    assert exit_code == 0
    assert written_boards(config_file) == [
        {
            "name": "Alder Green",
            "crs": "ZZA",
            "directions": [
                {"label": "Towards Northgate Central", "destinations": ["NTH", "SMR"]},
                {"label": "Towards Westerton", "destinations": ["WTN"]},
            ],
        }
    ]
    assert "stations" not in console.lines[-1]


def test_setup_writes_the_label_the_user_types_for_a_direction(tmp_path: Path) -> None:
    # Given a picked station with destinations put in A and B
    config_file = keys_only_config(tmp_path)

    # When the user types a new label for direction A
    console = ScriptedConsole("ZZ2 2ZZ", "1", "1,3", "2", "Northbound", "", "")
    run_setup(config_file, console)

    # Then that label is written, and B keeps its default
    labels = [d["label"] for d in written_boards(config_file)[0]["directions"]]
    assert labels == ["Northbound", "Towards Westerton"]


def test_setup_refuses_a_destination_in_both_directions_and_asks_again(
    tmp_path: Path,
) -> None:
    # Given Northgate Central is already in direction A
    config_file = keys_only_config(tmp_path)

    # When the user tries to put it in B too, then puts Westerton there instead
    console = ScriptedConsole("ZZ2 2ZZ", "1", "1,3", "1", "2", "", "", "")
    exit_code = run_setup(config_file, console)

    # Then setup refuses, asks for B again, and writes only Westerton in B
    assert exit_code == 0
    b_questions = [q for q in console.questions if q.startswith("Direction B")]
    assert len(b_questions) == 2
    directions = written_boards(config_file)[0]["directions"]
    assert directions[1]["destinations"] == ["WTN"]


def test_setup_asks_for_station_names_when_the_board_is_empty(tmp_path: Path) -> None:
    # Given a picked station whose board is empty
    config_file = keys_only_config(tmp_path)

    # When setup builds its directions and the user types one station name for
    # each, then accepts the default labels
    console = ScriptedConsole(
        "ZZ2 2ZZ", "2", "hazel", "", "elm road low", "", "", "", ""
    )
    exit_code = run_setup(config_file, console)

    # Then it writes the CRS codes the names resolve to, with labels towards them
    assert exit_code == 0
    assert written_boards(config_file) == [
        {
            "name": "Alder Park",
            "crs": "ZZB",
            "directions": [
                {"label": "Towards Hazel Cross", "destinations": ["ZZH"]},
                {"label": "Towards Elm Road Low Level", "destinations": ["ZZF"]},
            ],
        }
    ]


def test_setup_lists_several_matching_stations_to_pick_and_asks_again_for_none(
    tmp_path: Path,
) -> None:
    # Given a picked station whose board is empty
    config_file = keys_only_config(tmp_path)

    # When the user types a name matching two stations for A and picks the second,
    # then a name matching none for B, then one that matches
    console = ScriptedConsole(
        "ZZ2 2ZZ", "2", "elm road", "2", "", "nowhere", "hazel", "", "", "", ""
    )
    exit_code = run_setup(config_file, console)

    # Then setup lists both matches to pick from, says when none matches and asks
    # again, and writes the stations picked
    assert exit_code == 0
    assert listed(console)[-2:] == [
        ["Elm", "Road", "(ZZD)"],
        ["Elm", "Road", "Low", "Level", "(ZZF)"],
    ]
    assert any("nowhere" in line for line in console.lines)
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["ZZF"], ["ZZH"]]


def test_setup_asks_again_when_a_direction_is_left_without_a_station(
    tmp_path: Path,
) -> None:
    # Given a picked station whose board is empty
    config_file = keys_only_config(tmp_path)

    # When the user finishes direction A without typing a station, then types one
    console = ScriptedConsole(
        "ZZ2 2ZZ", "2", "", "hazel", "", "elm road low", "", "", "", ""
    )
    exit_code = run_setup(config_file, console)

    # Then setup asks for A again and writes the board
    assert exit_code == 0
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["ZZH"], ["ZZF"]]


def test_setup_asks_again_for_a_destination_number_not_on_the_board(
    tmp_path: Path,
) -> None:
    # Given a picked station whose board lists three destinations
    config_file = keys_only_config(tmp_path)

    # When the user answers direction A with a number not listed, then with words,
    # then with a listed number
    console = ScriptedConsole("ZZ2 2ZZ", "1", "9", "north", "1", "2", "", "", "")
    exit_code = run_setup(config_file, console)

    # Then setup asks for A again each time and writes the board
    assert exit_code == 0
    a_questions = [q for q in console.questions if q.startswith("Direction A")]
    assert len(a_questions) == 3
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["NTH"], ["WTN"]]


def naptan_of(*stations: tuple[str, str, float, float]) -> bytes:
    """A NaPTAN national rail file holding active stations: CRS, name, latitude and
    longitude."""
    stop_points = "".join(
        f"""<StopPoint Status="active"><Place><Location><Translation>
        <Longitude>{longitude}</Longitude><Latitude>{latitude}</Latitude>
        </Translation></Location></Place><StopClassification><OffStreet><Rail>
        <AnnotatedRailRef><CrsRef>{crs}</CrsRef>
        <StationName>{name} Rail Station</StationName></AnnotatedRailRef>
        </Rail></OffStreet></StopClassification></StopPoint>"""
        for crs, name, latitude, longitude in stations
    )
    return (
        '<NaPTAN xmlns="http://www.naptan.org.uk/"><StopPoints>'
        f"{stop_points}</StopPoints></NaPTAN>"
    ).encode()


def test_setup_stops_asking_for_stations_at_the_four_the_screen_fits(
    tmp_path: Path,
) -> None:
    # Given five active stations near the home postcode, all with empty boards
    config_file = keys_only_config(tmp_path)
    naptan = naptan_of(
        *(
            (f"ZO{letter}", f"Oak {letter}", 53.0025 + n / 10_000, 2.002)
            for n, letter in enumerate("ABCDE", start=1)
        )
    )

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "naptan.api.dft.gov.uk":
            return httpx.Response(200, content=naptan)
        return upstream_services(request)

    # When the user picks four of them, typing a station for each direction
    one_station = ["oak d", "", "oak e", "", "", ""]
    console = ScriptedConsole(
        "ZZ2 2ZZ", *(answer for n in "1234" for answer in (n, *one_station))
    )
    exit_code = run_setup(config_file, console, upstream)

    # Then setup says the screen fits no more, asks for no fifth, and writes four
    assert exit_code == 0
    assert any("no more than 4" in line for line in console.lines)
    picks = [q for q in console.questions if q.startswith("Station number to add")]
    assert len(picks) == 4
    assert [board["crs"] for board in written_boards(config_file)] == [
        "ZOA",
        "ZOB",
        "ZOC",
        "ZOD",
    ]


@pytest.mark.parametrize(
    ("failing_host", "status", "named"),
    [
        ("api1.raildata.org.uk", 401, "rail.api_key"),
        ("api1.raildata.org.uk", 403, "rail.api_key"),
        ("api1.raildata.org.uk", 500, "Rail Data Marketplace"),
        ("naptan.api.dft.gov.uk", 500, "NaPTAN"),
    ],
    ids=["rdm 401", "rdm 403", "rdm 500", "naptan 500"],
)
def test_setup_stops_naming_the_key_or_service_that_failed_and_writes_nothing(
    tmp_path: Path, failing_host: str, status: int, named: str
) -> None:
    # Given Rail Data Marketplace or NaPTAN answers with an error
    config_file = keys_only_config(tmp_path)

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == failing_host:
            return httpx.Response(status)
        return upstream_services(request)

    # When setup reads the stations, then a picked station's board
    console = ScriptedConsole("ZZ2 2ZZ", "1")
    exit_code = run_setup(config_file, console, upstream)

    # Then it exits non-zero naming the key or service, and config.yml is unchanged
    assert exit_code != 0
    assert named in console.lines[-1]
    assert config_file.read_text(encoding="utf-8") == KEYS_ONLY


def test_setup_with_no_active_station_within_1_5_km_says_so_and_writes_no_boards(
    tmp_path: Path,
) -> None:
    # Given no active rail station within 1.5 km of the home postcode
    config_file = keys_only_config(tmp_path)

    # When setup reaches rail
    console = ScriptedConsole("ZZ1 1ZZ")
    exit_code = run_setup(config_file, console)

    # Then it says none was found, asks for no station, and writes boards empty
    assert exit_code == 0
    assert any("No active rail station within 1.5 km" in line for line in console.lines)
    assert not [q for q in console.questions if q.startswith("Station number")]
    assert written_boards(config_file) == []


@pytest.mark.parametrize(
    "board",
    [b"<html>not json</html>", b"[]", b'{"trainServices": {}}'],
    ids=["not json", "not an object", "trainServices not a list"],
)
def test_setup_stops_when_a_board_cannot_be_read_and_writes_nothing(
    tmp_path: Path, board: bytes
) -> None:
    # Given Rail Data Marketplace returns a board setup cannot read
    config_file = keys_only_config(tmp_path)

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api1.raildata.org.uk":
            return httpx.Response(200, content=board)
        return upstream_services(request)

    # When setup reads a picked station's board
    console = ScriptedConsole("ZZ2 2ZZ", "1", "1", "2", "", "", "")
    exit_code = run_setup(config_file, console, upstream)

    # Then it exits non-zero naming Rail Data Marketplace, and writes nothing
    assert exit_code != 0
    assert "Rail Data Marketplace" in console.output
    assert config_file.read_text(encoding="utf-8") == KEYS_ONLY


def board_to(*destinations: tuple[str, str]) -> bytes:
    """A ZZA departure board with one train to each destination: CRS and name."""
    services = [
        {"destination": [{"locationName": name, "crs": crs}]}
        for crs, name in destinations
    ]
    return json.dumps({"trainServices": services}).encode()


def test_setup_skips_the_places_a_board_gives_without_a_usable_destination(
    tmp_path: Path,
) -> None:
    # Given a board with one train to Northgate Central and others whose destination
    # is missing, has no CRS, or has a CRS that is not three letters
    config_file = keys_only_config(tmp_path)
    good = {"destination": [{"locationName": "Northgate Central", "crs": "NTH"}]}
    bad: list[dict[str, object]] = [
        {"std": "08:02"},
        {"destination": []},
        {"destination": [{"locationName": "Nowhere"}]},
        {"destination": [{"locationName": "Nowhere", "crs": "nw1"}]},
    ]
    board = json.dumps({"trainServices": [good, *bad]}).encode()

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api1.raildata.org.uk":
            return httpx.Response(200, content=board)
        return upstream_services(request)

    # When the user picks Northgate Central for A and types a name for B
    console = ScriptedConsole("ZZ2 2ZZ", "1", "1", "", "hazel", "", "", "", "")
    exit_code = run_setup(config_file, console, upstream)

    # Then only Northgate Central is listed and setup completes
    assert exit_code == 0
    assert listed(console)[3:] == [["Northgate", "Central", "(NTH)", "x1"]]
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["NTH"], ["ZZH"]]


def test_setup_explains_how_to_type_names_when_the_board_is_empty(
    tmp_path: Path,
) -> None:
    # Given a picked station whose board is empty
    config_file = keys_only_config(tmp_path)

    # When setup asks for the directions
    console = ScriptedConsole(
        "ZZ2 2ZZ", "2", "hazel", "", "elm road low", "", "", "", ""
    )
    run_setup(config_file, console)

    # Then it says once that the board is empty and names are typed instead
    said = "The board has no trains now: type station names for each direction."
    assert console.lines.count(said) == 1
    assert console.questions.index("Direction A station name: ") > 0


def test_setup_asks_again_for_a_number_that_is_not_ascii_digits(
    tmp_path: Path,
) -> None:
    # Given a nearby station list and a board with destinations
    config_file = keys_only_config(tmp_path)

    # When the user types a superscript two at each number prompt, then a real number
    console = ScriptedConsole(
        "ZZ2 2ZZ", "\u00b2", "1", "\u00b2", "1,\u00b2", "1", "2", "", "", ""
    )
    exit_code = run_setup(config_file, console)

    # Then each is asked again, the number prompt says a blank answer types names,
    # and setup completes
    assert exit_code == 0
    a_question = next(q for q in console.questions if q.startswith("Direction A"))
    assert "blank to type names" in a_question
    assert len(written_boards(config_file)) == 1


def test_setup_refuses_a_station_typed_for_b_that_is_already_in_a_from_the_board(
    tmp_path: Path,
) -> None:
    # Given ZZA's board has trains to Hazel Cross and Elm Road
    config_file = keys_only_config(tmp_path)
    board = board_to(("ZZH", "Hazel Cross"), ("ZZD", "Elm Road"))

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api1.raildata.org.uk":
            return httpx.Response(200, content=board)
        return upstream_services(request)

    # When the user picks Hazel Cross from the board for A, then types its name for B,
    # then picks Elm Road for B
    console = ScriptedConsole("ZZ2 2ZZ", "1", "1", "", "hazel", "", "2", "", "", "")
    exit_code = run_setup(config_file, console, upstream)

    # Then setup refuses Hazel Cross for B, asks again, and writes one in each
    assert exit_code == 0
    assert any("already in direction A" in line for line in console.lines)
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["ZZH"], ["ZZD"]]


def test_setup_keeps_a_destination_once_when_the_user_lists_it_twice(
    tmp_path: Path,
) -> None:
    # Given a picked station whose board lists Northgate Central, Westerton and
    # Southmoor
    config_file = keys_only_config(tmp_path)

    # When the user answers direction A with a number twice
    console = ScriptedConsole("ZZ2 2ZZ", "1", "1,1,3", "2", "", "", "")
    exit_code = run_setup(config_file, console)

    # Then A holds each destination once
    assert exit_code == 0
    directions = written_boards(config_file)[0]["directions"]
    assert directions[0]["destinations"] == ["NTH", "SMR"]


def test_setup_matches_typed_names_only_to_active_stations_with_a_crs(
    tmp_path: Path,
) -> None:
    # Given a picked station whose board is empty, and NaPTAN marks Cedar Vale
    # inactive
    config_file = keys_only_config(tmp_path)

    # When the user types Cedar Vale for A, then Hazel Cross, then Elm Road Low Level
    # for B
    console = ScriptedConsole(
        "ZZ2 2ZZ", "2", "cedar", "hazel", "", "elm road low", "", "", "", ""
    )
    exit_code = run_setup(config_file, console)

    # Then setup says no rail station matches Cedar Vale, and writes the others
    assert exit_code == 0
    assert any("No rail station matches 'cedar'" in line for line in console.lines)
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["ZZH"], ["ZZF"]]


@pytest.mark.parametrize(
    "body",
    [
        b"<NaPTAN><broken",
        b'<!DOCTYPE NaPTAN [<!ENTITY x "y">]><NaPTAN>&x;</NaPTAN>',
    ],
    ids=["garbled", "entity declaration"],
)
def test_setup_stops_when_naptan_returns_a_file_it_cannot_read(
    tmp_path: Path, body: bytes
) -> None:
    # Given NaPTAN answers with a file it cannot read
    config_file = keys_only_config(tmp_path)

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "naptan.api.dft.gov.uk":
            return httpx.Response(200, content=body)
        return upstream_services(request)

    # When setup downloads it
    console = ScriptedConsole("ZZ2 2ZZ")
    exit_code = run_setup(config_file, console, upstream)

    # Then it exits non-zero naming NaPTAN, and config.yml is unchanged
    assert exit_code != 0
    assert "NaPTAN" in console.lines[-1]
    assert config_file.read_text(encoding="utf-8") == KEYS_ONLY


def test_setup_refuses_a_station_picked_twice_and_asks_for_its_board_once(
    tmp_path: Path,
) -> None:
    # Given a station already added
    config_file = keys_only_config(tmp_path)
    board_requests: list[str] = []

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api1.raildata.org.uk":
            board_requests.append(request.url.path)
        return upstream_services(request)

    # When the user picks it again, then is done
    console = ScriptedConsole("ZZ2 2ZZ", "1", "1", "2", "", "", "1", "")
    exit_code = run_setup(config_file, console, upstream)

    # Then setup says it is already added, asks again, and writes one board from one
    # board request
    assert exit_code == 0
    assert any("Alder Green is already added." in line for line in console.lines)
    assert len(written_boards(config_file)) == 1
    assert len(board_requests) == 1


def test_setup_asks_for_more_of_a_name_that_matches_over_20_stations(
    tmp_path: Path,
) -> None:
    # Given a picked station whose board is empty, and 21 stations named Ash
    config_file = keys_only_config(tmp_path)
    naptan = naptan_of(
        ("ZZQ", "Quay", 53.0030, 2.002),
        *(
            (f"ZA{letter}", f"Ash {letter}", 54.0, 2.0)
            for letter in "ABCDEFGHIJKLMNOPQRSTU"
        ),
    )

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "naptan.api.dft.gov.uk":
            return httpx.Response(200, content=naptan)
        return upstream_services(request)

    # When the user types "ash" for A, then more of a name
    console = ScriptedConsole(
        "ZZ2 2ZZ", "1", "ash", "ash c", "", "ash d", "", "", "", ""
    )
    exit_code = run_setup(config_file, console, upstream)

    # Then setup says how many match without listing them, asks again, and writes
    # the stations typed in full
    assert exit_code == 0
    assert any("21 stations match 'ash'" in line for line in console.lines)
    assert not any("Ash U" in line for line in console.lines)
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["ZAC"], ["ZAD"]]
