"""Validated settings loaded from config.yml."""

import datetime
import logging
import re
import sys
from pathlib import Path
from typing import Annotated, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import (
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

Crs = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]

_CLOCK_TIME = re.compile(r"(\d{1,2}):(\d{2})$")


class _UnquotedClock(str):
    """An HH:MM the YAML wrote without quotes (YAML 1.1 may read it as a base-60 number)."""


class _RepeatedKey(yaml.YAMLError):
    """A mapping gives the same key twice; YAML would silently keep the last."""

    def __init__(self, key: object, mark: yaml.Mark) -> None:
        super().__init__(key)
        self.key = key
        self.mark = mark


class _ConfigLoader(yaml.SafeLoader):  # pylint: disable=too-many-ancestors
    """SafeLoader that marks unquoted HH:MM scalars so the schedule can refuse them,
    and refuses a key given twice."""

    def construct_mapping(
        self, node: yaml.MappingNode, deep: bool = False
    ) -> dict[object, object]:
        keys = [self.construct_object(key, deep=deep) for key, _ in node.value]
        for index, key in enumerate(keys):
            if key in keys[:index]:
                raise _RepeatedKey(key, node.value[index][0].start_mark)
        return super().construct_mapping(node, deep=deep)


_ConfigLoader.add_implicit_resolver("!unquoted-clock", _CLOCK_TIME, list("0123456789"))


def _construct_unquoted_clock(
    loader: yaml.SafeLoader, node: yaml.ScalarNode
) -> _UnquotedClock:
    return _UnquotedClock(loader.construct_scalar(node))


_ConfigLoader.add_constructor("!unquoted-clock", _construct_unquoted_clock)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Tfl(_Strict):
    """TfL API credentials."""

    app_key: SecretStr


class Rail(_Strict):
    """National Rail Data Marketplace credentials."""

    api_key: SecretStr


WAKE_LEAD_MINUTES = 10  # the feed wakes this long before the screen does
_DAY_MINUTES = 24 * 60


def _minutes(moment: datetime.time) -> int:
    return moment.hour * 60 + moment.minute


class Schedule(_Strict):
    """When the screen sleeps and how often it refreshes."""

    sleep_start: datetime.time
    sleep_end: datetime.time
    refresh_seconds: int = Field(gt=0)

    @field_validator("sleep_start", "sleep_end", mode="before")
    @classmethod
    def _time_must_be_a_quoted_clock_time(cls, value: object) -> datetime.time:
        match = _CLOCK_TIME.fullmatch(value) if isinstance(value, str) else None
        if (
            isinstance(value, _UnquotedClock)
            or match is None
            or int(match[1]) > 23
            or int(match[2]) > 59
        ):
            raise ValueError('use a quoted clock time such as "06:30"')
        return datetime.time(int(match[1]), int(match[2]))

    def is_quiet(self, moment: datetime.time) -> bool:
        """Whether moment, in local wall time, is in [sleep_start, sleep_end minus
        the lead), which may cross midnight. Empty when shorter than the lead."""
        minutes = _minutes(moment)
        start = _minutes(self.sleep_start)
        length = (_minutes(self.sleep_end) - start) % _DAY_MINUTES - WAKE_LEAD_MINUTES
        return (minutes - start) % _DAY_MINUTES < length


class Direction(_Strict):
    """One direction of travel at a station, and its destination CRS codes."""

    label: str
    destinations: list[Crs] = Field(min_length=1)


class Board(_Strict):
    """A rail station shown on the screen."""

    name: str
    crs: Crs
    directions: list[Direction] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def _a_destination_belongs_to_one_direction(self) -> Self:
        first, second = self.directions
        if set(first.destinations) & set(second.destinations):
            raise ValueError("a destination may belong to only one direction")
        return self


class BusStop(_Strict):
    """A bus or tram stop shown on the screen."""

    naptan_id: str

    @property
    def is_tram(self) -> bool:
        """Whether this is a tram stop: TfL tram stops' NaPTAN ids start 940."""
        return self.naptan_id.startswith("940")


class Weather(_Strict):
    """Where the forecast is for, and how many days it shows."""

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    days: int = Field(ge=1, le=7)

    @field_validator("latitude", "longitude")
    @classmethod
    def _at_most_two_decimals(cls, value: float) -> float:
        if round(value, 2) != value:
            raise ValueError("use at most 2 decimal places")
        return value


class Settings(_Strict):
    """Everything config.yml holds."""

    tfl: Tfl
    rail: Rail
    schedule: Schedule
    boards: list[Board]
    bus_stops: list[BusStop]
    timezone: ZoneInfo = ZoneInfo("Europe/London")
    terminus: dict[str, object] | None = None
    weather: Weather
    calendar: dict[str, object] | None = None

    @field_validator("timezone", mode="before")
    @classmethod
    def _timezone_must_be_a_known_zone(cls, value: object) -> ZoneInfo:
        # pydantic's own message quotes the rejected value, which could be a key
        # pasted into the wrong field: refuse with a message that never does.
        if isinstance(value, str):
            try:
                return ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError):
                pass
        raise ValueError("use an IANA time zone such as Europe/London")


def get_settings(config_file_path: str | Path) -> Settings:
    """Load and validate config.yml."""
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
    try:
        return Settings.model_validate(raw)
    except ValidationError as error:
        for problem in error.errors(include_input=False, include_url=False):
            # An empty or non-mapping file fails at the top, with no field to name.
            location = ".".join(str(part) for part in problem["loc"]) or "config"
            logger.critical("%s: %s", location, problem["msg"])
        sys.exit(1)
