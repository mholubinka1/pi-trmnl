import math

import httpx
import pytest
from conftest import recorded_naptan

from dashboard_feed.naptan import RailStation, rail_stations


def read_stations() -> list[RailStation]:
    return list(rail_stations(httpx.MockTransport(recorded_naptan)))


def test_rail_stations_carry_their_location_and_status() -> None:
    # Given NaPTAN's national rail stops
    # When Setup reads every rail station
    stations = [station for station in read_stations() if station.crs != "ZZG"]

    # Then each carries its CRS, name, coordinates and status, in file order, one per
    # rail reference: Elm Road's two share their StopPoint's coordinates
    assert stations == [
        RailStation("ZZB", "Alder Park Rail Station", 53.0042, 2.0031, "active"),
        RailStation("ZZA", "Alder Green Rail Station", 53.0015, 2.0008, "active"),
        RailStation("ZZC", "Cedar Vale Rail Station", 53.0061, 1.9972, "inactive"),
        RailStation("ZZD", "Elm Road Rail Station", 53.049, 2.061, "active"),
        RailStation("ZZF", "Elm Road Low Level Rail Station", 53.049, 2.061, "active"),
        RailStation("ZZA", "Alder Green Rail Station", 53.0016, 2.0009, "active"),
        RailStation("ZZH", "Hazel Cross Rail Station", 53.01, 2.01, "active"),
    ]


def test_a_latitude_that_is_not_a_number_reads_as_nan() -> None:
    # Given NaPTAN gives Birch Lane a latitude that is not a number
    # When Setup reads every rail station
    (birch_lane,) = [station for station in read_stations() if station.crs == "ZZG"]

    # Then Birch Lane's latitude is NaN and its longitude is kept
    assert math.isnan(birch_lane.latitude)
    assert birch_lane.longitude == 2.01


@pytest.mark.parametrize(
    ("latitude", "longitude", "nan_latitude", "nan_longitude"),
    [
        ("inf", "2.0", True, False),
        ("1e999", "2.0", True, False),
        ("-91", "2.0", True, False),
        ("53.0", "500", False, True),
    ],
    ids=["inf", "overflow", "latitude out of range", "longitude out of range"],
)
def test_a_coordinate_that_is_not_on_earth_reads_as_nan(
    latitude: str, longitude: str, nan_latitude: bool, nan_longitude: bool
) -> None:
    # Given NaPTAN gives a station a coordinate that is infinite or out of range
    body = (
        '<NaPTAN xmlns="http://www.naptan.org.uk/"><StopPoints>'
        '<StopPoint Status="active"><Place><Location><Translation>'
        f"<Longitude>{longitude}</Longitude><Latitude>{latitude}</Latitude>"
        "</Translation></Location></Place><StopClassification><OffStreet><Rail>"
        "<AnnotatedRailRef><CrsRef>ZZX</CrsRef>"
        "<StationName>Odd Rail Station</StationName></AnnotatedRailRef>"
        "</Rail></OffStreet></StopClassification></StopPoint></StopPoints></NaPTAN>"
    ).encode()

    # When Setup reads it
    (station,) = rail_stations(
        httpx.MockTransport(lambda request: httpx.Response(200, content=body))
    )

    # Then the bad coordinate reads as NaN and the good one is kept
    assert math.isnan(station.latitude) == nan_latitude
    assert math.isnan(station.longitude) == nan_longitude
