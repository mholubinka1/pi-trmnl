"""The rail stations near a point."""

from collections.abc import Iterable
from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt

from dashboard_feed.naptan import RailStation
from dashboard_feed.postcode import Coordinates

NEARBY_METRES = 1500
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
