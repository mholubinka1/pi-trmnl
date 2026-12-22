"""The current time, behind a seam so tests can stop it."""

import datetime
from typing import Protocol
from zoneinfo import ZoneInfo


class Clock(Protocol):  # pylint: disable=too-few-public-methods
    """Anything that can say what time it is."""

    def now(self) -> datetime.datetime:
        """The current moment, timezone-aware."""


class SystemClock:  # pylint: disable=too-few-public-methods
    """The wall clock, in UTC."""

    def now(self) -> datetime.datetime:
        """The current moment in UTC."""
        return datetime.datetime.now(datetime.UTC)


class LocalClock:  # pylint: disable=too-few-public-methods
    """Another clock's moments, expressed in one time zone."""

    def __init__(self, clock: Clock, tz: ZoneInfo) -> None:
        self._clock = clock
        self._tz = tz

    def now(self) -> datetime.datetime:
        """The wrapped clock's moment in this zone."""
        return self._clock.now().astimezone(self._tz)


def within(
    started: datetime.datetime, now: datetime.datetime, ttl: datetime.timedelta
) -> bool:
    """Whether now is within ttl of started. A clock set back past it counts as
    stale."""
    # In UTC: moments sharing a zone subtract as wall times, so the repeated
    # October hour would otherwise read as no time at all.
    elapsed = now.astimezone(datetime.UTC) - started.astimezone(datetime.UTC)
    return datetime.timedelta(0) <= elapsed < ttl
