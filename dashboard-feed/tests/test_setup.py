import json
import sys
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


Answer = str | list[str]


class ScriptedConsole:
    """Replays the user's answers in order and records every line setup prints and
    every list it shows. A typed answer is the text typed; a pick from a list is the
    start of the picked item's text, matching exactly one item; a tick list's answer
    is a list of such starts. Running out of answers is the end of input."""

    def __init__(self, *answers: Answer) -> None:
        self.answers = list(answers)
        self.questions: list[str] = []
        self.lines: list[str] = []
        self.lists: list[list[str]] = []
        self.list_prompts: list[str] = []

    def _next(self) -> Answer:
        if not self.answers:
            raise SetupCancelled
        return self.answers.pop(0)

    def ask(self, prompt: str) -> str:
        self.questions.append(prompt)
        answer = self._next()
        assert isinstance(answer, str), f"{prompt!r} is typed, not ticked: {answer}"
        return answer

    def _item(self, start: str, prompt: str, items: list[str]) -> int:
        matching = [i for i, item in enumerate(items) if item.startswith(start)]
        assert (
            len(matching) == 1
        ), f"{start!r} picks {len(matching)} of {prompt!r}: {items}"
        return matching[0]

    def choose(self, prompt: str, items: list[str]) -> int:
        self.questions.append(prompt)
        self.lists.append(list(items))
        self.list_prompts.append(prompt)
        answer = self._next()
        assert isinstance(answer, str), f"{prompt!r} picks one item: {answer}"
        return self._item(answer, prompt, items)

    def tick(self, prompt: str, items: list[str]) -> list[int]:
        self.questions.append(prompt)
        self.lists.append(list(items))
        self.list_prompts.append(prompt)
        answer = self._next()
        assert isinstance(answer, list), f"{prompt!r} ticks a list: {answer!r}"
        return sorted(self._item(start, prompt, items) for start in answer)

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
    """Serve postcodes.io, NaPTAN, Rail Data Marketplace, and TfL with no bus or tram
    stop near anywhere."""
    if request.url.host == "api.tfl.gov.uk":
        return httpx.Response(200, json={"stopPoints": []})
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


@pytest.mark.parametrize(
    "answers",
    [("ZZ2 2ZZ",), ("ZZ2 2ZZ", "Alder Green"), ("ZZ2 2ZZ", "Alder Park", "elm road")],
    ids=["station list", "destinations list", "matching stations list"],
)
def test_setup_cancelled_at_a_list_writes_nothing(
    tmp_path: Path, answers: tuple[str, ...]
) -> None:
    # Given setup is showing a list
    config_file = keys_only_config(tmp_path)

    # When the user cancels there
    console = ScriptedConsole(*answers)
    exit_code = run_setup(config_file, console)

    # Then it says so, exits non-zero and writes nothing
    assert console.lists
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
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)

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


def test_setup_without_an_interactive_terminal_says_so_and_asks_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Given setup's input is not a terminal, as under pytest or a docker run
    # without -it
    config_file = keys_only_config(tmp_path)
    requests: list[httpx.Request] = []

    def upstream(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return upstream_services(request)

    # When setup is run
    exit_code = main(
        ["setup", "--config-file", str(config_file)],
        transport=httpx.MockTransport(upstream),
    )

    # Then it says it needs an interactive terminal, exits 1, and asks, fetches and
    # writes nothing
    assert exit_code == 1
    assert "needs an interactive terminal" in capsys.readouterr().out
    assert requests == []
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


def station_lists(console: ScriptedConsole) -> list[list[str]]:
    """Every nearby-station list setup showed, in order."""
    return [
        items
        for prompt, items in zip(console.list_prompts, console.lists)
        if prompt == "Station to add"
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

    # Then only the three are listed, nearest first, each with its distance in
    # metres, Alder Green once, at its nearer entry's distance, and "Done" last
    assert station_lists(console) == [
        [
            "Alder Green (ZZA) 124 m",
            "Alder Park (ZZB) 203 m",
            "Hazel Cross (ZZH) 991 m",
            "Done",
        ]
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
    assert station_lists(console) == [["Elm (ZZQ) 0 m", "Done"]]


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
    console = ScriptedConsole("ZZ2 2ZZ", "Alder Green")

    # When setup lists them for direction A
    run_setup(config_file, console)

    # Then each destination appears once with its count of trains, followed by the
    # way to type names instead
    *destinations, last = console.lists[1]
    assert sorted(destinations) == [
        "Northgate Central (NTH) x2",
        "Southmoor (SMR) x1",
        "Westerton (WTN) x1",
    ]
    assert last == "Type station names instead"


def written_boards(config_file: Path) -> list[dict[str, object]]:
    return yaml.safe_load(config_file.read_text(encoding="utf-8"))["boards"]


def test_setup_writes_a_board_with_default_labels_towards_each_directions_first(
    tmp_path: Path,
) -> None:
    # Given a picked station whose board lists Northgate Central, Westerton and
    # Southmoor
    config_file = keys_only_config(tmp_path)

    # When the user ticks Northgate Central and Southmoor for A and Westerton for B,
    # and accepts the default labels
    console = ScriptedConsole(
        "ZZ2 2ZZ",
        "Alder Green",
        ["Northgate", "Southmoor"],
        ["Westerton"],
        "",
        "",
        "Done",
    )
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
    console = ScriptedConsole(
        "ZZ2 2ZZ",
        "Alder Green",
        ["Northgate", "Southmoor"],
        ["Westerton"],
        "Northbound",
        "",
        "Done",
    )
    run_setup(config_file, console)

    # Then that label is written, and B keeps its default
    labels = [d["label"] for d in written_boards(config_file)[0]["directions"]]
    assert labels == ["Northbound", "Towards Westerton"]


def test_setup_asks_for_station_names_when_the_board_is_empty(tmp_path: Path) -> None:
    # Given a picked station whose board is empty
    config_file = keys_only_config(tmp_path)

    # When setup builds its directions and the user types one station name for
    # each, then accepts the default labels
    console = ScriptedConsole(
        "ZZ2 2ZZ", "Alder Park", "hazel", "", "elm road low", "", "", "", "Done"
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


def test_setup_leaves_direction_as_destinations_out_of_direction_bs_list(
    tmp_path: Path,
) -> None:
    # Given direction A holds Northgate Central from the board
    config_file = keys_only_config(tmp_path)

    # When direction B's list is shown
    console = ScriptedConsole("ZZ2 2ZZ", "Alder Green", ["Northgate"])
    run_setup(config_file, console)

    # Then it offers only the other destinations, and typing names
    assert sorted(console.lists[2][1:-1]) == [
        "Southmoor (SMR) x1",
        "Westerton (WTN) x1",
    ]
    assert console.lists[2][-1] == "Type station names instead"


def test_setup_lists_several_matching_stations_to_pick_and_asks_again_for_none(
    tmp_path: Path,
) -> None:
    # Given a picked station whose board is empty
    config_file = keys_only_config(tmp_path)

    # When the user types a name matching two stations for A and picks "None of
    # these", types it again and picks the second, then types a name matching no
    # station for B, then one that matches
    console = ScriptedConsole(
        "ZZ2 2ZZ",
        "Alder Park",
        "elm road",
        "None of these",
        "elm road",
        "Elm Road Low",
        "",
        "nowhere",
        "hazel",
        "",
        "",
        "",
        "Done",
    )
    exit_code = run_setup(config_file, console)

    # Then setup lists both matches to pick from with a way out, asks for the name
    # again after "None of these", says when none matches, and writes the stations
    # picked
    assert exit_code == 0
    match_lists = [items for items in console.lists if items[-1] == "None of these"]
    assert (
        match_lists
        == [["Elm Road (ZZD)", "Elm Road Low Level (ZZF)", "None of these"]] * 2
    )
    assert console.questions.count("Direction A station name: ") == 3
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
        "ZZ2 2ZZ", "Alder Park", "", "hazel", "", "elm road low", "", "", "", "Done"
    )
    exit_code = run_setup(config_file, console)

    # Then setup asks for A again and writes the board
    assert exit_code == 0
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["ZZH"], ["ZZF"]]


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


def test_setup_stops_listing_stations_once_their_directions_fill_the_screen(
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

    # When the user picks four of them, each with two directions: 8 cards
    two_directions = ["oak d", "", "oak e", "", "", ""]
    console = ScriptedConsole(
        "ZZ2 2ZZ",
        *(answer for letter in "ABCD" for answer in (f"Oak {letter}", *two_directions)),
    )
    exit_code = run_setup(config_file, console, upstream)

    # Then setup says the screen fits no more, lists no fifth time, and writes four
    assert exit_code == 0
    assert "The screen fits no more than 8 cards." in console.lines
    assert len(station_lists(console)) == 4
    assert [board["crs"] for board in written_boards(config_file)] == [
        "ZOA",
        "ZOB",
        "ZOC",
        "ZOD",
    ]


def test_setup_gives_a_station_direction_a_only_when_one_card_is_left(
    tmp_path: Path,
) -> None:
    # Given six active stations near the home postcode, all with empty boards
    config_file = keys_only_config(tmp_path)
    naptan = naptan_of(
        *(
            (f"ZO{letter}", f"Oak {letter}", 53.0025 + n / 10_000, 2.002)
            for n, letter in enumerate("ABCDEF", start=1)
        )
    )

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "naptan.api.dft.gov.uk":
            return httpx.Response(200, content=naptan)
        return upstream_services(request)

    # When the user picks three stations with two directions and one with one
    # (7 cards), then a fifth, typing a station for its direction A
    two_directions = ["oak e", "", "oak f", "", "", ""]
    one_direction = ["oak e", "", "", ""]
    console = ScriptedConsole(
        "ZZ2 2ZZ",
        *(answer for letter in "ABC" for answer in (f"Oak {letter}", *two_directions)),
        "Oak D",
        *one_direction,
        "Oak E",
        "oak f",
        "",
        "",
    )
    exit_code = run_setup(config_file, console, upstream)

    # Then setup says why the fifth gets direction A only, writes it with one
    # direction, and lists stations no more
    assert exit_code == 0
    assert any("direction A only" in line for line in console.lines)
    boards = written_boards(config_file)
    assert [len(board["directions"]) for board in boards] == [2, 2, 2, 1, 1]
    assert len(station_lists(console)) == 5
    assert "The screen fits no more than 8 cards." in console.lines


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
    console = ScriptedConsole("ZZ2 2ZZ", "Alder Green")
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
    assert station_lists(console) == []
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
    console = ScriptedConsole("ZZ2 2ZZ", "Alder Green")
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

    # When the user ticks Northgate Central for A and types a name for B
    console = ScriptedConsole(
        "ZZ2 2ZZ", "Alder Green", ["Northgate"], "hazel", "", "", "", "Done"
    )
    exit_code = run_setup(config_file, console, upstream)

    # Then only Northgate Central is listed and setup completes
    assert exit_code == 0
    assert console.lists[1][:-1] == ["Northgate Central (NTH) x1"]
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["NTH"], ["ZZH"]]


def test_setup_explains_how_to_type_names_when_the_board_is_empty(
    tmp_path: Path,
) -> None:
    # Given a picked station whose board is empty
    config_file = keys_only_config(tmp_path)

    # When setup asks for the directions
    console = ScriptedConsole(
        "ZZ2 2ZZ", "Alder Park", "hazel", "", "elm road low", "", "", "", "Done"
    )
    run_setup(config_file, console)

    # Then it says once that the board is empty and names are typed instead
    said = "The board has no trains now: type station names for each direction."
    assert console.lines.count(said) == 1
    assert console.questions.index("Direction A station name: ") > 0
    # and lists no destinations to tick
    assert console.lists == station_lists(console)


def test_setup_asks_for_names_for_b_when_a_has_every_destination(
    tmp_path: Path,
) -> None:
    # Given a picked station whose board lists Northgate Central, Westerton and
    # Southmoor
    config_file = keys_only_config(tmp_path)

    # When the user ticks all three for direction A
    console = ScriptedConsole(
        "ZZ2 2ZZ",
        "Alder Green",
        ["Northgate", "Westerton", "Southmoor"],
        "hazel",
        "",
        "",
        "",
        "Done",
    )
    exit_code = run_setup(config_file, console)

    # Then setup says why and asks for B's station names without a list
    assert exit_code == 0
    assert len(console.lists) == 3  # stations, A's destinations, stations again
    assert any("Every destination" in line for line in console.lines)
    directions = written_boards(config_file)[0]["directions"]
    assert directions[1]["destinations"] == ["ZZH"]


def test_setup_skips_direction_b_left_blank_when_a_has_every_destination(
    tmp_path: Path,
) -> None:
    # Given direction A holds every destination on the board, so B has no list
    config_file = keys_only_config(tmp_path)

    # When the user leaves B's names blank
    console = ScriptedConsole(
        "ZZ2 2ZZ",
        "Alder Green",
        ["Northgate", "Westerton", "Southmoor"],
        "",
        "",
        "Done",
    )
    exit_code = run_setup(config_file, console)

    # Then the board has direction A only
    assert exit_code == 0
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["NTH", "WTN", "SMR"]]


def test_setup_keeps_ticked_destinations_and_adds_typed_names(tmp_path: Path) -> None:
    # Given a picked station whose board lists destinations
    config_file = keys_only_config(tmp_path)

    # When the user ticks Northgate Central and "Type station names instead" for A,
    # types Hazel Cross, then ticks Westerton for B
    console = ScriptedConsole(
        "ZZ2 2ZZ",
        "Alder Green",
        ["Northgate", "Type station names"],
        "hazel",
        "",
        ["Westerton"],
        "",
        "",
        "Done",
    )
    exit_code = run_setup(config_file, console)

    # Then direction A holds both
    assert exit_code == 0
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["NTH", "ZZH"], ["WTN"]]


def test_setup_writes_a_station_with_one_direction_when_b_is_skipped(
    tmp_path: Path,
) -> None:
    # Given direction A holds Northgate Central from the board
    config_file = keys_only_config(tmp_path)

    # When the user ticks "No direction B" and accepts A's default label
    console = ScriptedConsole(
        "ZZ2 2ZZ", "Alder Green", ["Northgate"], ["No direction B"], "", "Done"
    )
    exit_code = run_setup(config_file, console)

    # Then B's list offered "No direction B" first, and the board has direction A only
    assert exit_code == 0
    assert console.lists[2][0] == "No direction B"
    assert written_boards(config_file) == [
        {
            "name": "Alder Green",
            "crs": "ZZA",
            "directions": [
                {"label": "Towards Northgate Central", "destinations": ["NTH"]}
            ],
        }
    ]
    assert get_settings(config_file).boards[0].directions[0].label == (
        "Towards Northgate Central"
    )


def test_setup_asks_again_when_no_direction_b_is_ticked_with_destinations(
    tmp_path: Path,
) -> None:
    # Given direction A holds Northgate Central from the board
    config_file = keys_only_config(tmp_path)

    # When the user ticks "No direction B" and Westerton, then Westerton alone
    console = ScriptedConsole(
        "ZZ2 2ZZ",
        "Alder Green",
        ["Northgate"],
        ["No direction B", "Westerton"],
        ["Westerton"],
        "",
        "",
        "Done",
    )
    exit_code = run_setup(config_file, console)

    # Then setup says to tick it on its own, asks again, and writes both directions
    assert exit_code == 0
    assert any("on its own" in line for line in console.lines)
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["NTH"], ["WTN"]]


def test_setup_skips_direction_b_when_its_names_are_left_blank(
    tmp_path: Path,
) -> None:
    # Given a picked station whose board is empty, so B has no list
    config_file = keys_only_config(tmp_path)

    # When the user types Hazel Cross for A and leaves B's names blank
    console = ScriptedConsole("ZZ2 2ZZ", "Alder Park", "hazel", "", "", "", "Done")
    exit_code = run_setup(config_file, console)

    # Then B's prompt said a blank answer skips it, and the board has direction A only
    assert exit_code == 0
    assert any(
        "blank" in line and "direction B" in line
        for line in console.lines + console.questions
    )
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["ZZH"]]


def test_setup_asks_for_station_names_when_nothing_is_ticked(tmp_path: Path) -> None:
    # Given a picked station whose board lists destinations
    config_file = keys_only_config(tmp_path)

    # When the user ticks nothing for direction A, types Hazel Cross, then ticks
    # Westerton for B
    console = ScriptedConsole(
        "ZZ2 2ZZ", "Alder Green", [], "hazel", "", ["Westerton"], "", "", "Done"
    )
    exit_code = run_setup(config_file, console)

    # Then direction A is the typed station
    assert exit_code == 0
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["ZZH"], ["WTN"]]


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

    # When the user ticks Hazel Cross for A, then types its name for B, then ticks
    # Elm Road for B
    console = ScriptedConsole(
        "ZZ2 2ZZ",
        "Alder Green",
        ["Hazel Cross"],
        ["Type station names"],
        "hazel",
        "",
        ["Elm Road"],
        "",
        "",
        "Done",
    )
    exit_code = run_setup(config_file, console, upstream)

    # Then setup refuses Hazel Cross for B, asks again, and writes one in each
    assert exit_code == 0
    assert any("already in direction A" in line for line in console.lines)
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["ZZH"], ["ZZD"]]


def test_setup_matches_typed_names_only_to_active_stations_with_a_crs(
    tmp_path: Path,
) -> None:
    # Given a picked station whose board is empty, and NaPTAN marks Cedar Vale
    # inactive
    config_file = keys_only_config(tmp_path)

    # When the user types Cedar Vale for A, then Hazel Cross, then Elm Road Low Level
    # for B
    console = ScriptedConsole(
        "ZZ2 2ZZ",
        "Alder Park",
        "cedar",
        "hazel",
        "",
        "elm road low",
        "",
        "",
        "",
        "Done",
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


def test_setup_leaves_an_added_station_out_of_the_list_and_writes_on_done(
    tmp_path: Path,
) -> None:
    # Given Alder Green has been added
    config_file = keys_only_config(tmp_path)
    board_requests: list[str] = []

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api1.raildata.org.uk":
            board_requests.append(request.url.path)
        return upstream_services(request)

    # When the station list is shown again and the user chooses "Done"
    console = ScriptedConsole(
        "ZZ2 2ZZ", "Alder Green", ["Northgate"], ["Westerton"], "", "", "Done"
    )
    exit_code = run_setup(config_file, console, upstream)

    # Then Alder Green is no longer listed, and the one board added is written from
    # one board request
    assert exit_code == 0
    assert station_lists(console)[1] == [
        "Alder Park (ZZB) 203 m",
        "Hazel Cross (ZZH) 991 m",
        "Done",
    ]
    assert [board["crs"] for board in written_boards(config_file)] == ["ZZA"]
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
        "ZZ2 2ZZ", "Quay", "ash", "ash c", "", "ash d", "", "", "", "Done"
    )
    exit_code = run_setup(config_file, console, upstream)

    # Then setup says how many match without listing them, asks again, and writes
    # the stations typed in full
    assert exit_code == 0
    assert any("21 stations match 'ash'" in line for line in console.lines)
    assert not any("Ash U" in line for line in console.lines)
    directions = written_boards(config_file)[0]["directions"]
    assert [d["destinations"] for d in directions] == [["ZAC"], ["ZAD"]]


def tfl_stop(
    naptan_id: str,
    name: str,
    metres: float,
    lines: tuple[str, ...],
    *,
    letter: str | None = None,
    towards: str | None = None,
    stop_type: str = "NaptanPublicBusCoachTram",
    modes: tuple[str, ...] = ("bus",),
) -> dict[str, object]:
    """One stop as TfL's StopPoint radius search returns it."""
    stop: dict[str, object] = {
        "naptanId": naptan_id,
        "commonName": name,
        "stopType": stop_type,
        "modes": list(modes),
        "distance": metres,
        "lines": [{"id": line.lower(), "name": line} for line in lines],
        "additionalProperties": (
            [{"category": "Direction", "key": "Towards", "value": towards}]
            if towards
            else []
        ),
        "children": [],
    }
    if letter:
        stop["stopLetter"] = letter
    return stop


def tfl_near_home(
    *stops: dict[str, object],
) -> Callable[[httpx.Request], httpx.Response]:
    """The usual upstream services, with TfL finding these stops near home."""

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.tfl.gov.uk":
            return httpx.Response(200, json={"stopPoints": list(stops)})
        return upstream_services(request)

    return upstream


def stop_lists(console: ScriptedConsole) -> list[list[str]]:
    """Every bus and tram stop list setup showed, in order."""
    return [
        items
        for prompt, items in zip(console.list_prompts, console.lists)
        if prompt == "Stop to add"
    ]


def test_setup_lists_the_bus_and_tram_stops_near_home_nearest_first_after_rail(
    tmp_path: Path,
) -> None:
    # Given TfL finds two bus stops near home, the further one first
    config_file = keys_only_config(tmp_path)
    upstream = tfl_near_home(
        tfl_stop(
            "490000000902M", "Beech Lane", 150.4, ("5",), letter="M", towards="Downtown"
        ),
        tfl_stop(
            "490000000901K",
            "Alder Road",
            79.6,
            ("12", "73"),
            letter="K",
            towards="Uptown",
        ),
    )

    # When the user adds no station and reaches bus and tram
    console = ScriptedConsole("ZZ2 2ZZ", "Done", "Done")
    exit_code = run_setup(config_file, console, upstream)

    # Then, after the station list, one list shows the stops nearest first, each
    # with its name, stop letter, towards, routes and metres, and Done last
    assert exit_code == 0
    assert console.list_prompts == ["Station to add", "Stop to add"]
    assert stop_lists(console) == [
        [
            "Alder Road (K) towards Uptown; routes 12, 73; 80 m",
            "Beech Lane (M) towards Downtown; routes 5; 150 m",
            "Done",
        ]
    ]


ALDER_ROAD = tfl_stop(
    "490000000901K", "Alder Road", 79.6, ("12", "73"), letter="K", towards="Uptown"
)
BEECH_LANE = tfl_stop(
    "490000000902M", "Beech Lane", 150.4, ("5",), letter="M", towards="Downtown"
)


def written_stops(config_file: Path) -> list[str]:
    written = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    return [stop["naptan_id"] for stop in written["bus_stops"]]


def test_setup_writes_the_picked_stops_in_pick_order(tmp_path: Path) -> None:
    # Given TfL finds Alder Road and Beech Lane near home
    config_file = keys_only_config(tmp_path)
    upstream = tfl_near_home(ALDER_ROAD, BEECH_LANE)

    # When the user picks Beech Lane, then Alder Road
    console = ScriptedConsole("ZZ2 2ZZ", "Done", "Beech Lane", "Alder Road")
    exit_code = run_setup(config_file, console, upstream)

    # Then each pick leaves the list, and bus_stops holds both in pick order
    assert exit_code == 0
    assert stop_lists(console)[1] == [
        "Alder Road (K) towards Uptown; routes 12, 73; 80 m",
        "Done",
    ]
    assert len(stop_lists(console)) == 2
    assert written_stops(config_file) == ["490000000902M", "490000000901K"]


OAK_TRAM = tfl_stop(
    "940GZZOAKTRM",
    "Oak Tram Stop",
    150,
    ("Tram",),
    stop_type="NaptanMetroStation",
    modes=("tram",),
)


def oaks_and_stops(
    *stops: dict[str, object]
) -> Callable[[httpx.Request], httpx.Response]:
    """Six active stations, Oak A to Oak F, with empty boards near home, and TfL
    finding these stops."""
    naptan = naptan_of(
        *(
            (f"ZO{letter}", f"Oak {letter}", 53.0025 + n / 10_000, 2.002)
            for n, letter in enumerate("ABCDEF", start=1)
        )
    )
    tfl = tfl_near_home(*stops)

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "naptan.api.dft.gov.uk":
            return httpx.Response(200, content=naptan)
        return tfl(request)

    return upstream


def oak_picks(*directions: int) -> list[str]:
    """The answers that pick Oak A, Oak B and on, each with this many directions
    typed as station names and default labels; then Done."""
    answers: list[str] = []
    for letter, count in zip("ABCDEF", directions):
        typed_b = ["oak f", ""] if count == 2 else [""]
        answers += [f"Oak {letter}", "oak e", "", *typed_b, *[""] * count]
    return [*answers, "Done"]


def test_setup_offers_no_tram_stop_when_no_card_is_left(
    tmp_path: Path,
) -> None:
    # Given a tram stop and a bus stop near home
    config_file = keys_only_config(tmp_path)
    upstream = oaks_and_stops(
        OAK_TRAM, tfl_stop("490000000931A", "Oak Bus Stop", 120, ("7",), letter="A")
    )

    # When the user picks stations filling all 8 cards, then looks at the stops
    console = ScriptedConsole("ZZ2 2ZZ", *oak_picks(2, 2, 2, 2))
    exit_code = run_setup(config_file, console, upstream)

    # Then setup says why no tram stop is offered, and offers the bus stop
    assert exit_code == 0
    assert any("tram" in line.lower() and "card" in line for line in console.lines)
    assert stop_lists(console) == [["Oak Bus Stop (A); routes 7; 120 m", "Done"]]


def test_setup_does_not_mention_trams_when_none_are_nearby(
    tmp_path: Path,
) -> None:
    # Given only a bus stop near home
    config_file = keys_only_config(tmp_path)
    upstream = oaks_and_stops(
        tfl_stop("490000000931A", "Oak Bus Stop", 120, ("7",), letter="A")
    )

    # When the user picks stations with 7 cards' worth of directions
    console = ScriptedConsole("ZZ2 2ZZ", *oak_picks(2, 2, 2, 1), "Done")
    exit_code = run_setup(config_file, console, upstream)

    # Then setup does not mention tram stops, and offers the bus stop
    assert exit_code == 0
    assert not any("Tram stops" in line for line in console.lines)
    assert stop_lists(console) == [["Oak Bus Stop (A); routes 7; 120 m", "Done"]]


def test_setup_offers_no_more_bus_stops_once_five_are_picked(
    tmp_path: Path,
) -> None:
    # Given TfL finds seven bus stops and a tram stop near home
    config_file = keys_only_config(tmp_path)
    upstream = tfl_near_home(
        *(
            tfl_stop(f"49000000091{n}A", f"Stop {n}", 100 + n, ("1",), letter="A")
            for n in range(7)
        ),
        OAK_TRAM,
    )

    # When the user picks five of the bus stops, then the tram stop
    console = ScriptedConsole(
        "ZZ2 2ZZ", "Done", *(f"Stop {n}" for n in range(5)), "Oak Tram Stop"
    )
    exit_code = run_setup(config_file, console, upstream)

    # Then setup says why, offers the tram stop but no more bus stops, and stops
    # listing once nothing more fits
    assert exit_code == 0
    assert "The screen fits no more than 5 bus stops." in console.lines
    assert stop_lists(console)[5] == ["Oak Tram Stop; routes Tram; 150 m", "Done"]
    assert len(stop_lists(console)) == 6
    assert written_stops(config_file) == [
        *(f"49000000091{n}A" for n in range(5)),
        "940GZZOAKTRM",
    ]


def test_setup_offers_no_second_tram_stop_once_a_picked_one_fills_the_screen(
    tmp_path: Path,
) -> None:
    # Given two tram stops and a bus stop near home
    config_file = keys_only_config(tmp_path)
    second_tram = tfl_stop(
        "940GZZOAKTR2",
        "Oak Second Tram Stop",
        160,
        ("Tram",),
        stop_type="NaptanMetroStation",
        modes=("tram",),
    )
    upstream = oaks_and_stops(
        OAK_TRAM,
        second_tram,
        tfl_stop("490000000931A", "Oak Bus Stop", 120, ("7",), letter="A"),
    )

    # When the user picks stations with 7 cards' worth of directions, then a tram
    # stop, which takes the last card
    console = ScriptedConsole(
        "ZZ2 2ZZ", *oak_picks(2, 2, 2, 1), "Oak Tram Stop", "Done"
    )
    exit_code = run_setup(config_file, console, upstream)

    # Then the other tram stop leaves the list, saying why, and the bus stop stays
    assert exit_code == 0
    assert any("Tram stops are not offered" in line for line in console.lines)
    assert stop_lists(console)[1] == ["Oak Bus Stop (A); routes 7; 120 m", "Done"]
    assert written_stops(config_file) == ["940GZZOAKTRM"]


def test_setup_writes_a_picked_tram_stop_as_its_one_940_id(tmp_path: Path) -> None:
    # Given TfL finds a tram stop near home, with no stop letter or towards
    config_file = keys_only_config(tmp_path)
    upstream = tfl_near_home(
        tfl_stop(
            "940GZZEXTRAM",
            "Example Tram Stop",
            210.2,
            ("Tram",),
            stop_type="NaptanMetroStation",
            modes=("tram",),
        )
    )

    # When the user picks it
    console = ScriptedConsole("ZZ2 2ZZ", "Done", "Example Tram Stop")
    exit_code = run_setup(config_file, console, upstream)

    # Then it was listed by name, route and distance, and bus_stops holds its 940 id
    assert exit_code == 0
    assert stop_lists(console)[0][0] == "Example Tram Stop; routes Tram; 210 m"
    assert written_stops(config_file) == ["940GZZEXTRAM"]


def test_setup_leaves_out_stops_with_no_lines_and_other_modes(tmp_path: Path) -> None:
    # Given TfL finds a bus stop with no lines and an Underground station beside
    # Alder Road
    config_file = keys_only_config(tmp_path)
    upstream = tfl_near_home(
        ALDER_ROAD,
        tfl_stop("490000000903P", "Unused Stand", 40, (), letter="P"),
        tfl_stop(
            "940GZZEXTUBE",
            "Example Underground",
            60,
            ("Example",),
            stop_type="NaptanMetroStation",
            modes=("tube",),
        ),
    )

    # When setup lists the stops near home
    console = ScriptedConsole("ZZ2 2ZZ", "Done", "Done")
    exit_code = run_setup(config_file, console, upstream)

    # Then only Alder Road is listed
    assert exit_code == 0
    assert stop_lists(console) == [
        ["Alder Road (K) towards Uptown; routes 12, 73; 80 m", "Done"]
    ]


def test_setup_with_no_stop_near_home_says_tfl_covers_london_only(
    tmp_path: Path,
) -> None:
    # Given TfL finds no bus or tram stop near home
    config_file = keys_only_config(tmp_path)

    # When setup reaches bus and tram
    console = ScriptedConsole("ZZ2 2ZZ", "Done")
    exit_code = run_setup(config_file, console)

    # Then it says bus and tram boards need TfL, which covers London only, lists
    # nothing, and writes no stops
    assert exit_code == 0
    assert (
        "No bus or tram stop within 1 km: bus and tram boards need TfL, "
        "which covers London only." in console.lines
    )
    assert stop_lists(console) == []
    assert written_stops(config_file) == []


ALDER_GREEN_BOARD = ("Alder Green", ["Northgate"], ["Westerton"], "", "", "Done")


def tfl_answering(
    respond: Callable[[httpx.Request], httpx.Response],
) -> Callable[[httpx.Request], httpx.Response]:
    """The usual upstream services, with TfL answering as respond does."""

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.tfl.gov.uk":
            return respond(request)
        return upstream_services(request)

    return upstream


@pytest.mark.parametrize("status", [401, 403])
def test_setup_names_a_rejected_tfl_key_and_still_writes_the_rail_boards(
    tmp_path: Path, status: int
) -> None:
    # Given the user has added Alder Green's board, and TfL rejects the app key
    config_file = keys_only_config(tmp_path)
    upstream = tfl_answering(lambda request: httpx.Response(status))

    # When setup searches TfL for stops
    console = ScriptedConsole("ZZ2 2ZZ", *ALDER_GREEN_BOARD)
    exit_code = run_setup(config_file, console, upstream)

    # Then it names tfl.app_key without showing it, writes the rail board with no
    # stops, and exits 0
    assert exit_code == 0
    assert any(
        f"TfL rejected tfl.app_key (HTTP {status})" in line for line in console.lines
    )
    assert "test-tfl-key" not in console.output
    assert [board["crs"] for board in written_boards(config_file)] == ["ZZA"]
    assert written_stops(config_file) == []


def tfl_times_out(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("timed out", request=request)


@pytest.mark.parametrize(
    "respond",
    [
        lambda request: httpx.Response(503),
        tfl_times_out,
        lambda request: httpx.Response(200, content=b"<html>busy</html>"),
        lambda request: httpx.Response(200, json={"message": "unexpected"}),
        lambda request: httpx.Response(200, json={"stopPoints": [{"naptanId": 1}]}),
        lambda request: httpx.Response(
            200, json={"stopPoints": [{**ALDER_ROAD, "commonName": None}]}
        ),
        lambda request: httpx.Response(
            200,
            json={"stopPoints": [{**ALDER_ROAD, "lines": [{"id": "x", "name": None}]}]},
        ),
    ],
    ids=[
        "503",
        "timeout",
        "not JSON",
        "no stopPoints",
        "unreadable stop",
        "no name",
        "a route with no name",
    ],
)
def test_setup_says_why_tfl_failed_and_still_writes_the_rail_boards(
    tmp_path: Path, respond: Callable[[httpx.Request], httpx.Response]
) -> None:
    # Given the user has added Alder Green's board, and TfL fails
    config_file = keys_only_config(tmp_path)

    # When setup searches TfL for stops
    console = ScriptedConsole("ZZ2 2ZZ", *ALDER_GREEN_BOARD)
    exit_code = run_setup(config_file, console, tfl_answering(respond))

    # Then it says TfL failed on one line, writes the rail board with no stops, and
    # exits 0
    assert exit_code == 0
    said = [line for line in console.lines if line.startswith("TfL ")]
    assert len(said) == 1
    assert said[0].endswith("; no bus or tram stops added")
    assert "\n" not in said[0]
    assert [board["crs"] for board in written_boards(config_file)] == ["ZZA"]
    assert written_stops(config_file) == []


def test_setup_asks_tfl_for_stops_within_1_km_of_the_postcode_with_the_app_key(
    tmp_path: Path,
) -> None:
    # Given TfL records what it is asked
    config_file = keys_only_config(tmp_path)
    asked: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(200, json={"stopPoints": []})

    # When setup searches TfL for stops near ZZ2 2ZZ
    console = ScriptedConsole("ZZ2 2ZZ", "Done")
    run_setup(config_file, console, tfl_answering(respond))

    # Then it made one request, for a 1000 m radius around the postcode's
    # full-precision coordinates, for bus and tram, with the app key
    assert len(asked) == 1
    params = asked[0].url.params
    assert asked[0].url.path == "/StopPoint"
    assert (params["lat"], params["lon"], params["radius"]) == (
        "53.0025",
        "2.002",
        "1000",
    )
    assert params["modes"] == "bus,tram"
    assert asked[0].headers["app_key"] == "test-tfl-key"


@pytest.mark.parametrize(
    ("rail_answers", "closing_mentions"),
    [(("Done",), "stations"), (ALDER_GREEN_BOARD, None)],
    ids=["no station", "a station"],
)
def test_setup_no_longer_says_to_add_stops_by_hand_once_one_is_picked(
    tmp_path: Path, rail_answers: tuple[Answer, ...], closing_mentions: str | None
) -> None:
    # Given TfL finds Alder Road near home
    config_file = keys_only_config(tmp_path)

    # When the user picks it, with or without a station
    console = ScriptedConsole("ZZ2 2ZZ", *rail_answers, "Alder Road", "Done")
    exit_code = run_setup(config_file, console, tfl_near_home(ALDER_ROAD, BEECH_LANE))

    # Then the closing line says where setup wrote, and asks for stations by hand
    # only when none was picked
    assert exit_code == 0
    closing = console.lines[-1]
    assert str(config_file) in closing
    assert "stops" not in closing
    if closing_mentions:
        assert closing_mentions in closing
    else:
        assert "by hand" not in closing


def test_setup_keeps_the_terminus_login(tmp_path: Path) -> None:
    # Given a keys-only config.yml with the Terminus login filled in
    config_file = tmp_path / "config.yml"
    terminus = {
        "url": "http://terminus.test:2300",
        "email": "owner@example.test",
        "password": "test-terminus-password",
        "device": "Test Kindle",
    }
    config_file.write_text(
        KEYS_ONLY + yaml.safe_dump({"terminus": terminus}), encoding="utf-8"
    )

    # When the user runs setup and enters a known postcode
    exit_code = run_setup(config_file, ScriptedConsole("ZZ1 1ZZ"))

    # Then the rewritten config.yml still holds the login, so provision can use it
    assert exit_code == 0
    written = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    assert written["terminus"] == terminus


def test_setup_treats_an_empty_terminus_block_as_none(tmp_path: Path) -> None:
    # Given a keys-only config.yml whose terminus block was left empty
    config_file = tmp_path / "config.yml"
    config_file.write_text(KEYS_ONLY + "terminus:\n", encoding="utf-8")

    # When the user runs setup and enters a known postcode
    exit_code = run_setup(config_file, ScriptedConsole("ZZ1 1ZZ"))

    # Then setup carries on as with no block, and writes none back
    assert exit_code == 0
    written = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    assert "terminus" not in written


def test_setup_refuses_a_bad_terminus_login_before_asking_anything(
    tmp_path: Path,
) -> None:
    # Given a keys-only config.yml whose Terminus login has no device
    config_file = tmp_path / "config.yml"
    config_text = KEYS_ONLY + yaml.safe_dump(
        {
            "terminus": {
                "email": "owner@example.test",
                "password": "test-terminus-password",
            }
        }
    )
    config_file.write_text(config_text, encoding="utf-8")

    # When the user runs setup
    console = ScriptedConsole("ZZ1 1ZZ")
    exit_code = run_setup(config_file, console)

    # Then it exits non-zero naming the field, asks nothing, changes nothing,
    # and never shows the password
    assert exit_code != 0
    assert "terminus.device" in console.output
    assert console.questions == []
    assert config_file.read_text(encoding="utf-8") == config_text
    assert "test-terminus-password" not in console.output


def test_setup_keeps_the_national_rail_feeds_keys(tmp_path: Path) -> None:
    # Given a config.yml that also holds National Rail's two optional keys
    config_file = tmp_path / "config.yml"
    rail = {
        "api_key": "test-rail-key",
        "disruptions_api_key": "test-live-key",
        "kb_api_key": "test-kb-key",
    }
    config_file.write_text(
        yaml.safe_dump({"tfl": {"app_key": "test-tfl-key"}, "rail": rail}),
        encoding="utf-8",
    )

    # When the user runs setup and enters a known postcode
    exit_code = run_setup(config_file, ScriptedConsole("ZZ1 1ZZ"))

    # Then the rewritten config.yml still holds both
    assert exit_code == 0
    written = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    assert written["rail"] == rail


def test_setup_keeps_the_bin_reminders_address(tmp_path: Path) -> None:
    # Given a keys-only config.yml that also points at the bin reminder
    config_file = tmp_path / "config.yml"
    bins = {"url": "http://bins.test:8090/collections.json"}
    config_file.write_text(KEYS_ONLY + yaml.safe_dump({"bins": bins}), encoding="utf-8")

    # When the user runs setup and enters a known postcode
    exit_code = run_setup(config_file, ScriptedConsole("ZZ1 1ZZ"))

    # Then the rewritten config.yml still points at it
    assert exit_code == 0
    written = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    assert written["bins"] == bins


def test_setup_refuses_a_bad_bin_reminder_address_before_asking_anything(
    tmp_path: Path,
) -> None:
    # Given a keys-only config.yml whose bins.url holds a login
    config_file = tmp_path / "config.yml"
    config_text = KEYS_ONLY + yaml.safe_dump(
        {"bins": {"url": "http://owner:test-bin-password@bins.test:8090/"}}
    )
    config_file.write_text(config_text, encoding="utf-8")

    # When the user runs setup
    console = ScriptedConsole("ZZ1 1ZZ")
    exit_code = run_setup(config_file, console)

    # Then it exits non-zero naming the field, asks nothing, changes nothing,
    # and never shows the password
    assert exit_code != 0
    assert "bins.url" in console.output
    assert console.questions == []
    assert config_file.read_text(encoding="utf-8") == config_text
    assert "test-bin-password" not in console.output
