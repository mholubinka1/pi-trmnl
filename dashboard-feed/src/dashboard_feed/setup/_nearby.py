"""The rail stations near a point."""

from collections.abc import Iterable
from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt

import httpx

from dashboard_feed.naptan import RailStation
from dashboard_feed.postcode import Coordinates
from dashboard_feed.stoppoints import TFL_API, bus_and_tram_stops, towards

NEARBY_METRES = 1500
STOP_RADIUS_METRES = 1000
_EARTH_RADIUS_METRES = 6_371_000


@dataclass(frozen=True)
class NearbyStation:
    """A station near the home postcode: its shortened name and how far it is."""

    crs: str
    name: str
    metres: int


def _haversine(home: Coordinates, latitude: float, longitude: float) -> float:
    """Metres from home to a point, by the haversine formula."""
    d_lat = radians(latitude - home.latitude)
    d_lon = radians(longitude - home.longitude)
    h = (
        sin(d_lat / 2) ** 2
        + cos(radians(home.latitude)) * cos(radians(latitude)) * sin(d_lon / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_METRES * asin(sqrt(h))


def nearby_stations(
    stations: Iterable[RailStation], home: Coordinates
) -> list[NearbyStation]:
    """Active stations with a CRS within NEARBY_METRES of home, one per CRS (its
    nearest), nearest first. A NaN coordinate is never within range."""
    nearest: dict[str, tuple[float, RailStation]] = {}
    for station in stations:
        if not station.is_usable:
            continue
        distance = _haversine(home, station.latitude, station.longitude)
        if (
            distance <= NEARBY_METRES
            and distance < nearest.get(station.crs, (float("inf"), station))[0]
        ):
            nearest[station.crs] = (distance, station)
    return [
        NearbyStation(crs, station.short_name, round(distance))
        for crs, (distance, station) in sorted(
            nearest.items(), key=lambda item: item[1][0]
        )
    ]


@dataclass(frozen=True)
class NearbyStop:
    """A bus or tram stop near the home postcode."""

    naptan_id: str
    name: str
    letter: str
    towards: str
    routes: tuple[str, ...]
    metres: int

    @property
    def label(self) -> str:
        """The stop as one list item."""
        parts = [self.name + (f" ({self.letter})" if self.letter else "")]
        if self.towards:
            parts[0] += f" towards {self.towards}"
        if self.routes:
            parts.append("routes " + ", ".join(self.routes))
        parts.append(f"{self.metres} m")
        return "; ".join(parts)


class StopsUnreadable(Exception):
    """TfL answered with stops of a shape setup does not know."""


def _text(value: object) -> str:
    """The value, which TfL gives as text; a TypeError when it is not."""
    if not isinstance(value, str):
        raise TypeError(f"expected text, got {type(value).__name__}")
    return value


def nearby_stops(
    client: httpx.Client, app_key: str, home: Coordinates
) -> list[NearbyStop]:
    """Bus and tram stops with a line within STOP_RADIUS_METRES of home, nearest
    first, from one TfL request."""
    response = client.get(
        f"{TFL_API}/StopPoint",
        params={
            "lat": home.latitude,
            "lon": home.longitude,
            "radius": STOP_RADIUS_METRES,
            "stopTypes": "NaptanPublicBusCoachTram,NaptanMetroStation",
            "modes": "bus,tram",
        },
        headers={"app_key": app_key},
    )
    response.raise_for_status()
    try:
        points = response.json()["stopPoints"]
        if not all(
            isinstance(p, dict) and isinstance(p["naptanId"], str) for p in points
        ):
            raise StopsUnreadable
        found = [
            stop
            for point in points
            for stop in bus_and_tram_stops(point)
            if stop.get("lines")
        ]
        found.sort(key=lambda stop: stop.get("distance", 0))
        return [
            NearbyStop(
                stop["naptanId"],
                _text(stop["commonName"]),
                stop.get("stopLetter", ""),
                towards(stop),
                tuple(_text(line["name"]) for line in stop["lines"]),
                round(stop.get("distance", 0)),
            )
            for stop in found
        ]
    except ValueError, KeyError, TypeError, AttributeError:
        raise StopsUnreadable from None
