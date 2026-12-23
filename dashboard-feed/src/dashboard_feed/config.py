"""Validated settings loaded from config.yml."""

import itertools
import logging
import re
import sys
from pathlib import Path
from typing import Annotated, Self
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

logger = logging.getLogger(__name__)

CRS_PATTERN = r"[A-Z]{3}"  # a station's three-letter CRS code
Crs = Annotated[str, StringConstraints(pattern=f"^{CRS_PATTERN}$")]


def _web_url(value: str) -> str:
    problem = ValueError(
        "must be an http:// or https:// URL with a host and no user or password"
    )
    try:
        parts = urlsplit(value)
        _ = parts.port  # a port that is not a number raises
    except ValueError:
        raise problem from None
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
    ):
        raise problem
    return value


WebUrl = Annotated[str, AfterValidator(_web_url)]


class _RepeatedKey(yaml.YAMLError):
    """A mapping gives the same key twice; YAML would silently keep the last."""

    def __init__(self, key: object, mark: yaml.Mark) -> None:
        super().__init__(key)
        self.key = key
        self.mark = mark


class _ConfigLoader(yaml.SafeLoader):  # pylint: disable=too-many-ancestors
    """SafeLoader that refuses a key given twice."""

    def construct_mapping(
        self, node: yaml.MappingNode, deep: bool = False
    ) -> dict[object, object]:
        keys = [self.construct_object(key, deep=deep) for key, _ in node.value]
        for index, key in enumerate(keys):
            if key in keys[:index]:
                raise _RepeatedKey(key, node.value[index][0].start_mark)
        return super().construct_mapping(node, deep=deep)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Tfl(_Strict):
    """TfL API credentials."""

    app_key: SecretStr


class Rail(_Strict):
    """National Rail Data Marketplace credentials."""

    api_key: SecretStr
    disruptions_api_key: SecretStr | None = None
    kb_api_key: SecretStr | None = None


class Schedule(_Strict):
    """How often the screen refreshes."""

    refresh_seconds: int = Field(gt=0)


MAX_BUS_STOPS = 5  # the buses card holds this many rows; tram stops are cards
MAX_CARDS = 8  # the screen holds this many cards
TRAM_CARDS = 1  # a tram stop is one card, both directions merged


def cards(directions: int, tram_stops: int) -> int:
    """How many cards rail directions and tram stops take on the screen."""
    return directions + TRAM_CARDS * tram_stops


class Direction(_Strict):
    """One direction of travel at a station, and its destination CRS codes."""

    label: str
    destinations: list[Crs] = Field(min_length=1)


class Board(_Strict):
    """A rail station shown on the screen."""

    name: str
    crs: Crs
    directions: list[Direction] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def _a_destination_belongs_to_one_direction(self) -> Self:
        if any(
            set(a.destinations) & set(b.destinations)
            for a, b in itertools.combinations(self.directions, 2)
        ):
            raise ValueError("a destination may belong to only one direction")
        return self


class BusStop(_Strict):
    """A bus or tram stop shown on the screen."""

    naptan_id: str

    @property
    def is_tram(self) -> bool:
        """Whether this is a tram stop: TfL tram stops' NaPTAN ids start 940."""
        return self.naptan_id.startswith("940")


# An outward code (area letters, a digit, then a digit or letter), a space, and an
# inward code (a digit and two letters). Shape only: it does not know real areas.
_POSTCODE = re.compile(r"[A-Z]{1,2}[0-9][A-Z0-9]? [0-9][A-Z]{2}")


def normalise_postcode(text: str) -> str | None:
    """Upper case, with one space before the last three characters; None unless
    it has a UK postcode's shape."""
    compact = "".join(text.split()).upper()
    postcode = f"{compact[:-3]} {compact[-3:]}"
    return postcode if _POSTCODE.fullmatch(postcode) else None


class Terminus(_Strict):
    """The Terminus login `provision` uses, and the Kindle's label there."""

    url: WebUrl = "http://web:2300"
    email: str
    password: SecretStr
    device: str


class Bins(_Strict):
    """Where the bin reminder's JSON is."""

    url: WebUrl


class Weather(_Strict):
    """The home postcode the forecast is for, and how many days it shows."""

    postcode: str
    days: int = Field(ge=1, le=7)

    @model_validator(mode="before")
    @classmethod
    def _no_latitude_or_longitude(cls, data: object) -> object:
        # Refused at the block, with no values quoted, so it reads as a pointer to
        # the new key rather than a pair of unknown fields.
        if isinstance(data, dict) and ("latitude" in data or "longitude" in data):
            raise ValueError(
                "latitude and longitude are no longer read; use postcode instead"
            )
        return data

    @field_validator("postcode", mode="before")
    @classmethod
    def _normalised_uk_postcode(cls, value: object) -> object:
        """Upper case, with one space before the last three characters; refused,
        without quoting it, unless it has a UK postcode's shape."""
        if not isinstance(value, str):
            return value
        postcode = normalise_postcode(value)
        if postcode is None:
            raise ValueError("use a UK postcode such as AB1 2CD")
        return postcode


class Settings(_Strict):
    """Everything config.yml holds."""

    tfl: Tfl
    rail: Rail
    schedule: Schedule
    boards: list[Board]
    bus_stops: list[BusStop]
    timezone: ZoneInfo = ZoneInfo("Europe/London")
    terminus: Terminus | None = None
    weather: Weather
    calendar: dict[str, object] | None = None
    bins: Bins | None = None

    @field_validator("bus_stops")
    @classmethod
    def _bus_stops_must_fit_the_screen(cls, stops: list[BusStop]) -> list[BusStop]:
        buses = sum(not stop.is_tram for stop in stops)
        if buses > MAX_BUS_STOPS:
            raise ValueError(
                f"{buses} bus stops is more than the screen's {MAX_BUS_STOPS}: "
                "drop a bus stop"
            )
        return stops

    @model_validator(mode="after")
    def _cards_must_fit_the_screen(self) -> Self:
        used = cards(
            sum(len(board.directions) for board in self.boards),
            sum(stop.is_tram for stop in self.bus_stops),
        )
        if used > MAX_CARDS:
            raise ValueError(
                f"{used} cards (rail directions plus {TRAM_CARDS} per tram stop) is "
                f"more than the screen's {MAX_CARDS}: drop a direction, station or "
                "tram stop"
            )
        return self

    @field_validator("timezone", mode="before")
    @classmethod
    def _timezone_must_be_a_known_zone(cls, value: object) -> ZoneInfo:
        # pydantic's own message quotes the rejected value, which could be a key
        # pasted into the wrong field: refuse with a message that never does.
        if isinstance(value, str):
            try:
                return ZoneInfo(value)
            except ZoneInfoNotFoundError, ValueError:
                pass
        raise ValueError("use an IANA time zone such as Europe/London")


def load_config_yaml(config_file_path: str | Path) -> object:
    """Parse config.yml as get_settings does, exiting through SystemExit(1) with a
    logged reason when it cannot be read or parsed."""
    try:
        with open(config_file_path, encoding="utf-8") as config_file:
            raw = yaml.load(
                config_file, Loader=_ConfigLoader
            )  # nosec B506 - SafeLoader subclass
    except OSError as error:
        logger.critical("Cannot read %s: %s", config_file_path, error.strerror)
        sys.exit(1)
    except UnicodeDecodeError:
        logger.critical("Cannot read %s: it is not UTF-8 text", config_file_path)
        sys.exit(1)
    except _RepeatedKey as error:
        logger.critical(
            "Cannot load %s: %s is given twice (line %d)",
            config_file_path,
            error.key,
            error.mark.line + 1,
        )
        sys.exit(1)
    except yaml.YAMLError as error:
        # Log the position only: a YAML error's message can quote a line of the file.
        mark = getattr(error, "problem_mark", None)
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        logger.critical(
            "Cannot parse %s: %s%s", config_file_path, type(error).__name__, where
        )
        sys.exit(1)
    return raw


def problems(error: ValidationError, prefix: str = "") -> list[str]:
    """One "field: reason" line per problem, never showing the input."""
    lines = []
    for problem in error.errors(include_input=False, include_url=False):
        # An empty or non-mapping file fails at the top, with no field to name.
        location = ".".join([*([prefix] if prefix else []), *map(str, problem["loc"])])
        lines.append(f"{location or 'config'}: {problem['msg']}")
    return lines


def get_settings(config_file_path: str | Path) -> Settings:
    """Load and validate config.yml."""
    raw = load_config_yaml(config_file_path)
    try:
        return Settings.model_validate(raw)
    except ValidationError as error:
        for message in problems(error):
            logger.critical("%s", message)
        sys.exit(1)
