from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
import yaml
from conftest import VALID_CONFIG, StartFeed

from dashboard_feed import __main__
from dashboard_feed.__main__ import main
from dashboard_feed.config import get_settings
from dashboard_feed.setup import SetupCancelled

POSTCODES_FIXTURES = Path(__file__).parent / "fixtures" / "postcodes-io"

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
    """Serve postcodes.io: ZZ1 1ZZ is known, anything else is not found."""
    if request.url.host != "api.postcodes.io":
        return httpx.Response(404)
    asked = "".join(request.url.path.removeprefix("/postcodes/").split()).upper()
    if asked == "ZZ11ZZ":
        return httpx.Response(
            200, content=(POSTCODES_FIXTURES / "ZZ1-1ZZ.json").read_bytes()
        )
    return httpx.Response(404, json={"status": 404, "error": "Postcode not found"})


def run_setup(
    config_file: Path,
    console: ScriptedConsole,
    upstream: Callable[[httpx.Request], httpx.Response] = postcodes_io,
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
    # and setup says where it wrote, and that stations and stops are still to add
    assert str(config_file) in console.lines[-1]
    assert "stations and stops" in console.lines[-1]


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
        transport=httpx.MockTransport(postcodes_io),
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
        transport=httpx.MockTransport(postcodes_io),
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
        transport=httpx.MockTransport(postcodes_io),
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
