"""Provisioning Terminus from config.yml: the extension, its screen, the Home
playlist and the Kindle's settings."""

import copy
import json
import logging
from collections.abc import Callable
from importlib.resources import files
from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import VALID_CONFIG

from dashboard_feed.__main__ import main

TERMINUS_BLOCK = """\
terminus:
  url: http://terminus.test:2300
  email: owner@example.test
  password: test-terminus-password
  device: Test Kindle
"""


def unreachable(request: httpx.Request) -> httpx.Response:
    """A Terminus no request ever reaches."""
    raise httpx.ConnectError("connection refused", request=request)


class FakeTerminus:
    """An in-memory Terminus speaking the API calls the #15 spike confirmed. The
    extension's screen appears only once its first scheduled run would have finished:
    here, on the second listing of screens after the extension exists."""

    def __init__(self, password: str = "test-terminus-password") -> None:
        self.password = password
        self.models: list[dict[str, Any]] = [
            {
                "id": 5,
                "name": "amazon_kindle_paperwhite_7th_gen",
                "label": "Amazon Kindle Paperwhite (7th Gen)",
                "mime_type": "image/png",
                "bit_depth": 4,
                "colors": 16,
                "offset_x": 0,
                "offset_y": 0,
                "css": {"classes": {"device": "screen--kindle"}},
                "default_palette_id": 3,
                "width": 1072,
                "height": 1448,
                "rotation": 0,
                "scale_factor": 1.5,
            }
        ]
        self.devices: list[dict[str, Any]] = [
            {
                "id": 1,
                "label": "Test Kindle",
                "model_id": 5,
                "playlist_id": None,
                "refresh_rate": 900,
                "sleep_start_at": None,
                "sleep_stop_at": None,
            },
            {
                "id": 2,
                "label": "Other Device",
                "model_id": 5,
                "playlist_id": None,
                "refresh_rate": 900,
                "sleep_start_at": None,
                "sleep_stop_at": None,
            },
        ]
        self.extensions: list[dict[str, Any]] = []
        self.exchanges: dict[int, list[dict[str, Any]]] = {}
        self.screens: list[dict[str, Any]] = []
        self.playlists: list[dict[str, Any]] = []
        self.created = 0
        self.renders = True
        self._listings_since_extension = 0
        self._ids = iter(range(100, 10_000))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != "terminus.test" or request.url.port != 2300:
            raise httpx.ConnectError("unknown host", request=request)
        path, method = request.url.path, request.method
        if (method, path) == ("POST", "/login"):
            body = json.loads(request.content)
            if body != {"login": "owner@example.test", "password": self.password}:
                return httpx.Response(
                    401, json={"error": "There was an error signing in"}
                )
            return httpx.Response(
                200, json={"access_token": "access", "refresh_token": "refresh"}
            )
        if request.headers.get("Authorization") != "access":
            return httpx.Response(401, json={"error": "Please log in to continue."})
        body = json.loads(request.content) if request.content else {}
        parts = path.strip("/").split("/")
        if parts[0] != "api":
            return httpx.Response(404)
        return self._api(method, parts[1:], body)

    def _api(
        self, method: str, parts: list[str], body: dict[str, Any]
    ) -> httpx.Response:
        kind = parts[0]
        table = {
            "models": self.models,
            "devices": self.devices,
            "extensions": self.extensions,
            "screens": self.screens,
            "playlists": self.playlists,
        }.get(kind)
        if table is None:
            return httpx.Response(404)
        if method == "GET" and len(parts) == 1:
            if kind == "screens":
                self._maybe_render()
            return httpx.Response(200, json={"data": table})
        if kind == "extensions" and len(parts) == 3 and parts[2] == "exchanges":
            exchanges = self.exchanges.setdefault(int(parts[1]), [])
            if method == "GET":
                return httpx.Response(200, json={"data": exchanges})
            exchange = {"id": next(self._ids), **body["exchange"]}
            exchanges.append(exchange)
            self.created += 1
            return httpx.Response(201, json={"data": exchange})
        if (
            method == "POST"
            and len(parts) == 1
            and kind in ("extensions", "playlists", "models")
        ):
            record = {"id": next(self._ids), **body[kind[:-1]]}
            if kind == "extensions":
                record["model_ids"] = body.get("model_ids", [])
                record["device_ids"] = body.get("device_ids", [])
            table.append(record)
            self.created += 1
            return httpx.Response(201, json={"data": record})
        if method == "PATCH" and len(parts) == 2:
            record = next((r for r in table if r["id"] == int(parts[1])), None)
            if record is None:
                return httpx.Response(404)
            fields = body[kind[:-1]]
            if kind == "playlists" and "name" not in fields:
                return httpx.Response(422, json={"error": "name is missing"})
            if (
                kind == "devices"
                and "playlist_id" in fields
                and fields["playlist_id"] is None
            ):
                return httpx.Response(422, json={"error": "playlist_id must be filled"})
            record.update(fields)
            if kind == "extensions":
                # PATCH replaces both lists with what was sent, [] when left out
                record["model_ids"] = body.get("model_ids", [])
                record["device_ids"] = body.get("device_ids", [])
            return httpx.Response(200, json={"data": record})
        return httpx.Response(404)

    def _maybe_render(self) -> None:
        """The extension's first scheduled run finishes after a little while, making
        one screen for each of its models."""
        if not self.extensions or not self.renders:
            return
        self._listings_since_extension += 1
        if self._listings_since_extension < 2:
            return
        for extension in self.extensions:
            name = f"extension-{extension['name']}"
            for model_id in extension["model_ids"]:
                if all(
                    (s["name"], s["model_id"]) != (name, model_id) for s in self.screens
                ):
                    self.screens.append(
                        {"id": next(self._ids), "name": name, "model_id": model_id}
                    )

    def model(self, name: str = "pi_trmnl_kindle_landscape") -> dict[str, Any]:
        return next(m for m in self.models if m["name"] == name)

    def device(self, label: str = "Test Kindle") -> dict[str, Any]:
        return next(d for d in self.devices if d["label"] == label)


RunProvision = Callable[..., int | str | None]


@pytest.fixture
def run_provision(tmp_path: Path) -> RunProvision:
    """Run provision on a config.yml holding the given text; return its exit code."""

    def run(
        config_text: str,
        terminus: Callable[[httpx.Request], httpx.Response] = unreachable,
    ) -> int | str | None:
        config_file = tmp_path / "config.yml"
        config_file.write_text(config_text, encoding="utf-8")
        try:
            return main(
                ["provision", "--config-file", str(config_file)],
                transport=httpx.MockTransport(terminus),
                sleep=lambda _seconds: None,
            )
        except SystemExit as exit_:
            return exit_.code

    return run


def test_provision_refuses_a_config_without_a_terminus_block(
    run_provision: RunProvision, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a valid config.yml with no terminus block
    # When provision runs
    with caplog.at_level(logging.INFO):
        exit_code = run_provision(VALID_CONFIG)

    # Then it exits non-zero, saying the block is needed, and asks Terminus nothing
    assert exit_code == 1
    assert "terminus" in caplog.text
    assert "provision" in caplog.text


def test_provision_names_a_missing_field_in_the_terminus_block(
    run_provision: RunProvision, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a terminus block with no password
    config = VALID_CONFIG + TERMINUS_BLOCK.replace(
        "  password: test-terminus-password\n", ""
    )

    # When provision runs
    exit_code = run_provision(config)

    # Then it exits non-zero naming the field
    assert exit_code == 1
    assert "terminus.password" in caplog.text


def test_provision_never_logs_the_terminus_password(
    run_provision: RunProvision, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a terminus block with an unknown field beside the password
    config = VALID_CONFIG + TERMINUS_BLOCK + "  token: stray\n"

    # When provision runs and the config is refused
    with caplog.at_level(logging.DEBUG):
        exit_code = run_provision(config)

    # Then the refusal names the stray field and never the password
    assert exit_code == 1
    assert "terminus.token" in caplog.text
    assert "test-terminus-password" not in caplog.text


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("terminus.test:2300", id="no scheme"),
        pytest.param("http://", id="no host"),
        pytest.param("http://terminus.test:not-a-port", id="bad port"),
        pytest.param("ftp://terminus.test:2300", id="not http"),
        pytest.param("http://[::1", id="broken IPv6 host"),
        pytest.param("http://me:secret@terminus.test:2300", id="credentials"),
    ],
)
def test_provision_refuses_a_malformed_terminus_url(
    run_provision: RunProvision, caplog: pytest.LogCaptureFixture, url: str
) -> None:
    # Given a terminus url that is not a complete http(s) address
    config = VALID_CONFIG + TERMINUS_BLOCK.replace("http://terminus.test:2300", url)

    # When provision runs
    exit_code = run_provision(config)

    # Then it exits non-zero naming the field, in its own words, never echoing the
    # url's password
    assert exit_code == 1
    assert (
        "terminus.url: Value error, must be an http:// or https:// URL" in caplog.text
    )
    assert "secret" not in caplog.text


TEMPLATE = files("dashboard_feed") / "templates" / "dashboard.liquid"
FEED_URL = "http://dashboard-feed:8080/dashboard.json"


def test_provision_sets_up_an_empty_terminus_to_show_the_dashboard_on_the_kindle(
    run_provision: RunProvision,
) -> None:
    # Given a Terminus that knows only the Kindle and another device
    terminus = FakeTerminus()

    # When provision runs
    exit_code = run_provision(VALID_CONFIG + TERMINUS_BLOCK, terminus)

    # Then an every-minute extension renders the packaged template for the Kindle
    # alone, in its landscape model, fetching the feed
    assert exit_code == 0
    landscape = terminus.model()
    [extension] = terminus.extensions
    assert extension["name"] == "dashboard"
    assert extension["kind"] == "poll"
    assert (extension["unit"], extension["interval"]) == ("minute", 1)
    assert extension["template"] == TEMPLATE.read_text(encoding="utf-8")
    assert extension["model_ids"] == [landscape["id"]]
    assert extension["device_ids"] == [terminus.device()["id"]]
    assert [x["template"] for x in terminus.exchanges[extension["id"]]] == [FEED_URL]
    # and the Home playlist holds the screen it renders into
    [screen] = terminus.screens
    assert screen["name"] == "extension-dashboard"
    [home] = terminus.playlists
    assert home["name"] == "Home"
    assert home["items"] == [{"screen_id": screen["id"]}]
    # and the Kindle shows Home in the landscape model, sleeping and refreshing as
    # config.yml says
    kindle = terminus.device()
    assert kindle["playlist_id"] == home["id"]
    assert kindle["model_id"] == landscape["id"]
    assert (kindle["sleep_start_at"], kindle["sleep_stop_at"]) == ("00:30", "06:30")
    assert kindle["refresh_rate"] == 60
    # and no other device was touched
    assert terminus.device("Other Device")["playlist_id"] is None
    assert terminus.device("Other Device")["model_id"] == 5


def test_provision_run_again_brings_everything_up_to_date_and_creates_nothing(
    run_provision: RunProvision,
) -> None:
    # Given a Terminus already provisioned, since gone stale: an old template, the
    # extension rendering for no device, and an empty Home playlist
    terminus = FakeTerminus()
    assert run_provision(VALID_CONFIG + TERMINUS_BLOCK, terminus) == 0
    [extension] = terminus.extensions
    extension.update(template="<p>old</p>", device_ids=[])
    [home] = terminus.playlists
    home["items"] = []
    created_before = terminus.created

    # When provision runs again
    exit_code = run_provision(VALID_CONFIG + TERMINUS_BLOCK, terminus)

    # Then the same records are brought up to date, and nothing new is created
    assert exit_code == 0
    assert terminus.created == created_before
    assert terminus.extensions == [extension]
    assert extension["template"] == TEMPLATE.read_text(encoding="utf-8")
    assert extension["model_ids"] == [terminus.model()["id"]]
    assert extension["device_ids"] == [terminus.device()["id"]]
    assert len(terminus.exchanges[extension["id"]]) == 1
    [screen] = terminus.screens
    assert terminus.playlists == [home]
    assert home["items"] == [{"screen_id": screen["id"]}]
    assert terminus.device()["playlist_id"] == home["id"]


LANDSCAPE = {
    "name": "pi_trmnl_kindle_landscape",
    "width": 1072,
    "height": 1448,
    "rotation": 90,
    "scale_factor": 1.0,
}


def test_provision_gives_the_kindle_a_landscape_model_copied_from_its_own(
    run_provision: RunProvision,
) -> None:
    # Given a Terminus whose only Kindle model is the stock portrait one
    terminus = FakeTerminus()
    stock = copy.deepcopy(terminus.model("amazon_kindle_paperwhite_7th_gen"))

    # When provision runs
    exit_code = run_provision(VALID_CONFIG + TERMINUS_BLOCK, terminus)

    # Then a landscape model is made with the stock model's panel, colours and css,
    # sized and turned so the page is laid out sideways on the Kindle's panel
    assert exit_code == 0
    landscape = terminus.model()
    assert {key: landscape[key] for key in LANDSCAPE} == LANDSCAPE
    for key in ("mime_type", "bit_depth", "colors", "offset_x", "offset_y", "css"):
        assert landscape[key] == stock[key], key
    assert landscape["default_palette_id"] == stock["default_palette_id"]
    # and the stock model is left as it was
    assert terminus.model("amazon_kindle_paperwhite_7th_gen") == stock


def test_provision_puts_a_landscape_model_changed_by_hand_back(
    run_provision: RunProvision,
) -> None:
    # Given a provisioned Terminus whose landscape model was since turned upright
    terminus = FakeTerminus()
    assert run_provision(VALID_CONFIG + TERMINUS_BLOCK, terminus) == 0
    terminus.model().update(rotation=0, width=1448, height=1072)
    models_before = len(terminus.models)

    # When provision runs again
    exit_code = run_provision(VALID_CONFIG + TERMINUS_BLOCK, terminus)

    # Then the same model is put back, and no second one made
    assert exit_code == 0
    assert len(terminus.models) == models_before
    landscape = terminus.model()
    assert {key: landscape[key] for key in LANDSCAPE} == LANDSCAPE


def test_home_shows_the_landscape_screen_not_an_older_portrait_one(
    run_provision: RunProvision,
) -> None:
    # Given a Terminus still holding the dashboard screen rendered for the stock
    # portrait model
    terminus = FakeTerminus()
    portrait = {"id": 7, "name": "extension-dashboard", "model_id": 5}
    terminus.screens.append(portrait)

    # When provision runs
    exit_code = run_provision(VALID_CONFIG + TERMINUS_BLOCK, terminus)

    # Then Home holds the screen rendered for the landscape model
    assert exit_code == 0
    [screen] = [s for s in terminus.screens if s is not portrait]
    assert screen["model_id"] == terminus.model()["id"]
    [home] = terminus.playlists
    assert home["items"] == [{"screen_id": screen["id"]}]


def test_a_changed_sleep_window_changes_only_the_kindles_sleep_settings(
    run_provision: RunProvision,
) -> None:
    # Given a provisioned Terminus
    terminus = FakeTerminus()
    assert run_provision(VALID_CONFIG + TERMINUS_BLOCK, terminus) == 0
    before = copy.deepcopy(
        (terminus.extensions, terminus.exchanges, terminus.screens, terminus.playlists)
    )
    kindle_before = dict(terminus.device())

    # When the sleep window in config.yml changes and provision runs again
    config = VALID_CONFIG.replace('"00:30"', '"23:15"').replace('"06:30"', '"07:00"')
    exit_code = run_provision(config + TERMINUS_BLOCK, terminus)

    # Then the Kindle sleeps at the new times, and nothing else is different
    assert exit_code == 0
    kindle = terminus.device()
    assert (kindle["sleep_start_at"], kindle["sleep_stop_at"]) == ("23:15", "07:00")
    assert {**kindle, "sleep_start_at": None, "sleep_stop_at": None} == {
        **kindle_before,
        "sleep_start_at": None,
        "sleep_stop_at": None,
    }
    assert (
        terminus.extensions,
        terminus.exchanges,
        terminus.screens,
        terminus.playlists,
    ) == before


def test_provision_says_when_terminus_cannot_be_reached(
    run_provision: RunProvision, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a Terminus that refuses connections
    # When provision runs
    exit_code = run_provision(VALID_CONFIG + TERMINUS_BLOCK, unreachable)

    # Then it exits non-zero saying it could not reach Terminus at the url
    assert exit_code == 1
    assert "cannot reach Terminus" in caplog.text
    assert "http://terminus.test:2300" in caplog.text


def test_provision_says_when_terminus_refuses_the_login(
    run_provision: RunProvision, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a Terminus whose password is not the one in config.yml
    terminus = FakeTerminus(password="a-different-password")

    # When provision runs
    exit_code = run_provision(VALID_CONFIG + TERMINUS_BLOCK, terminus)

    # Then it exits non-zero saying the login was refused, naming the email but
    # never the password, and changes nothing
    assert exit_code == 1
    assert "refused the login" in caplog.text
    assert "owner@example.test" in caplog.text
    assert "test-terminus-password" not in caplog.text
    assert terminus.created == 0


def test_provision_says_when_terminus_has_no_device_with_the_configured_label(
    run_provision: RunProvision, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a config naming a device Terminus does not have
    config = VALID_CONFIG + TERMINUS_BLOCK.replace("Test Kindle", "Missing Kindle")
    terminus = FakeTerminus()

    # When provision runs
    exit_code = run_provision(config, terminus)

    # Then it exits non-zero naming the label, and creates nothing
    assert exit_code == 1
    assert "Missing Kindle" in caplog.text
    assert terminus.created == 0


def test_provision_gives_up_when_terminus_never_renders_the_screen(
    run_provision: RunProvision, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a Terminus whose renderer never finishes the extension's first run
    terminus = FakeTerminus()
    terminus.renders = False

    # When provision runs
    exit_code = run_provision(VALID_CONFIG + TERMINUS_BLOCK, terminus)

    # Then it exits non-zero naming the screen, and assigns the Kindle nothing
    assert exit_code == 1
    assert "extension-dashboard" in caplog.text
    assert terminus.device()["playlist_id"] is None


def test_provision_says_which_call_terminus_failed(
    run_provision: RunProvision, caplog: pytest.LogCaptureFixture
) -> None:
    # Given a Terminus that fails when asked for its device models
    terminus = FakeTerminus()

    def failing_models(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/models":
            return httpx.Response(500, text="internal detail")
        return terminus(request)

    # When provision runs
    exit_code = run_provision(VALID_CONFIG + TERMINUS_BLOCK, failing_models)

    # Then it exits non-zero naming the call and the status, not the response body
    assert exit_code == 1
    assert "GET /api/models with 500" in caplog.text
    assert "internal detail" not in caplog.text


@pytest.mark.parametrize(
    "body",
    [
        pytest.param("<html>proxy login</html>", id="not JSON"),
        pytest.param('{"items": []}', id="no data"),
    ],
)
def test_provision_says_when_terminus_answers_something_unexpected(
    run_provision: RunProvision, caplog: pytest.LogCaptureFixture, body: str
) -> None:
    # Given something in front of Terminus that answers the device models call with
    # a page that is not Terminus's
    terminus = FakeTerminus()

    def odd_models(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/models":
            return httpx.Response(200, text=body)
        return terminus(request)

    # When provision runs
    exit_code = run_provision(VALID_CONFIG + TERMINUS_BLOCK, odd_models)

    # Then it exits non-zero in one line naming the call, not with a traceback
    assert exit_code == 1
    assert "GET /api/models" in caplog.text
    assert "unexpected" in caplog.text
    assert "proxy login" not in caplog.text
