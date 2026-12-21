"""Setting Terminus up to show the dashboard on the Kindle."""

import datetime
import logging
from collections.abc import Callable
from typing import Any, Self, cast

import httpx

from dashboard_feed.config import Schedule, Terminus

logger = logging.getLogger(__name__)

MODEL = "amazon_kindle_paperwhite_7th_gen"
FEED_URL = "http://dashboard-feed:8080/dashboard.json"
LANDSCAPE_MODEL = "pi_trmnl_kindle_landscape"
# Copied from the stock model, so the panel, colours and css stay the Kindle's own.
COPIED_FROM_STOCK = (
    "mime_type",
    "bit_depth",
    "colors",
    "offset_x",
    "offset_y",
    "css",
    "default_palette_id",
)
SCREEN = "extension-dashboard"
SCREEN_POLL_SECONDS = 10
SCREEN_POLLS = 12  # about two minutes for the extension's first run


class _UnexpectedAnswer(Exception):
    """Terminus, or something in front of it, answered a call with a body that is
    not the JSON Terminus gives."""

    def __init__(self, response: httpx.Response) -> None:
        super().__init__(response.request.method, response.request.url.path)
        self.request = response.request


def _field(response: httpx.Response, name: str) -> Any:
    """A field of a JSON answer; _UnexpectedAnswer when the body has none."""
    try:
        return response.json()[name]
    except (ValueError, KeyError, TypeError) as error:
        raise _UnexpectedAnswer(response) from error


class _Terminus:
    """The few Terminus API calls provision makes, logged in."""

    def __init__(self, client: httpx.Client, token: str) -> None:
        self._client = client
        self._auth = {"Authorization": token}

    @classmethod
    def login(cls, client: httpx.Client, email: str, password: str) -> Self:
        """Log in to Terminus; return the API, carrying the access token."""
        answer = client.post("/login", json={"login": email, "password": password})
        answer.raise_for_status()
        return cls(client, _field(answer, "access_token"))

    def _call(self, method: str, path: str, body: Any = None) -> Any:
        response = self._client.request(
            method, f"/api/{path}", json=body, headers=self._auth
        )
        response.raise_for_status()
        return _field(response, "data")

    def list(self, kind: str) -> list[dict[str, Any]]:
        """Every record of a kind."""
        return cast(list[dict[str, Any]], self._call("GET", kind))

    def create(self, kind: str, body: Any) -> dict[str, Any]:
        """Create a record; return it."""
        return cast(dict[str, Any], self._call("POST", kind, body))

    def update(self, kind: str, record_id: int, body: Any) -> dict[str, Any]:
        """Change a record; return it."""
        return cast(dict[str, Any], self._call("PATCH", f"{kind}/{record_id}", body))


def _clock(moment: datetime.time) -> str:
    return moment.strftime("%H:%M")


def _upsert(
    terminus: _Terminus, kind: str, name: str, body: dict[str, Any]
) -> dict[str, Any]:
    """Update the record of a kind called name with body, or create it."""
    found = next((r for r in terminus.list(kind) if r["name"] == name), None)
    if found is None:
        return terminus.create(kind, body)
    return terminus.update(kind, found["id"], body)


def _landscape_model(terminus: _Terminus, stock: dict[str, Any]) -> dict[str, Any]:
    """The Kindle's landscape model: the stock one turned sideways. Terminus swaps
    width and height for a rotation of 90, so the page is laid out 1448x1072 and
    turned onto the Kindle's portrait panel."""
    model = {key: stock[key] for key in COPIED_FROM_STOCK if key in stock}
    model.update(
        name=LANDSCAPE_MODEL,
        label="Kindle PW 7th Gen, landscape (pi-trmnl)",
        width=1072,
        height=1448,
        rotation=90,
        scale_factor=1.0,
    )
    return _upsert(terminus, "models", LANDSCAPE_MODEL, {"model": model})


def _screen(
    terminus: _Terminus, model_id: int, sleep: Callable[[float], None]
) -> dict[str, Any] | None:
    """The extension's screen in the model, once its first run has made it."""
    for attempt in range(SCREEN_POLLS):
        if attempt:
            sleep(SCREEN_POLL_SECONDS)
        for screen in terminus.list("screens"):
            if screen["name"] == SCREEN and screen["model_id"] == model_id:
                return screen
    return None


def _provision(
    login: Terminus,
    schedule: Schedule,
    template: str,
    client: httpx.Client,
    sleep: Callable[[float], None],
) -> int:
    """Bring Terminus up to date to show the dashboard on the Kindle, creating what
    is missing; return the exit code."""
    terminus = _Terminus.login(client, login.email, login.password.get_secret_value())
    stock = next((m for m in terminus.list("models") if m["name"] == MODEL), None)
    device = next(
        (d for d in terminus.list("devices") if d["label"] == login.device), None
    )
    if stock is None or device is None:
        missing = (
            f"model {MODEL}" if stock is None else f"device labelled {login.device!r}"
        )
        logger.critical("Terminus has no %s", missing)
        return 1
    model = _landscape_model(terminus, stock)
    extension = _upsert(
        terminus,
        "extensions",
        "dashboard",
        {
            "model_ids": [model["id"]],
            "device_ids": [device["id"]],
            "extension": {
                "name": "dashboard",
                "label": "Dashboard",
                "kind": "poll",
                "mode": "text",
                "unit": "minute",
                "interval": 1,
                "template": template,
            },
        },
    )
    exchanges = f"extensions/{extension['id']}/exchanges"
    if not any(x["template"] == FEED_URL for x in terminus.list(exchanges)):
        terminus.create(exchanges, {"exchange": {"template": FEED_URL}})
    screen = _screen(terminus, model["id"], sleep)
    if screen is None:
        logger.critical("Terminus has not rendered the %s screen yet", SCREEN)
        return 1
    home = _upsert(
        terminus,
        "playlists",
        "Home",
        {
            "playlist": {
                "name": "Home",
                "label": "Home",
                "items": [{"screen_id": screen["id"]}],
            }
        },
    )
    terminus.update(
        "devices",
        device["id"],
        {
            "device": {
                "model_id": model["id"],
                "playlist_id": home["id"],
                "refresh_rate": schedule.refresh_seconds,
                "sleep_start_at": _clock(schedule.sleep_start),
                "sleep_stop_at": _clock(schedule.sleep_end),
            }
        },
    )
    logger.info("Terminus now shows the dashboard on %s", login.device)
    return 0


def provision(
    login: Terminus,
    schedule: Schedule,
    template: str,
    client: httpx.Client,
    sleep: Callable[[float], None],
) -> int:
    """Bring Terminus up to date to show the dashboard on the Kindle, creating what
    is missing, with the login and the Kindle's sleep window and refresh rate; return
    the exit code. Failures are one line, never a response body
    or the password."""
    try:
        return _provision(login, schedule, template, client, sleep)
    except httpx.TransportError as error:
        reason = str(error) or type(error).__name__
        logger.critical("cannot reach Terminus at %s: %s", login.url, reason)
    except httpx.HTTPStatusError as error:
        request, status = error.request, error.response.status_code
        if request.url.path == "/login" and status in (401, 403):
            logger.critical("Terminus refused the login for %s", login.email)
        else:
            logger.critical(
                "Terminus answered %s %s with %d",
                request.method,
                request.url.path,
                status,
            )
    except _UnexpectedAnswer as error:
        logger.critical(
            "Terminus answered %s %s with something unexpected: is it Terminus at %s?",
            error.request.method,
            error.request.url.path,
            login.url,
        )
    return 1
