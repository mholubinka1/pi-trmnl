import math

import httpx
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
