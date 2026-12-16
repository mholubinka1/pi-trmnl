from pathlib import Path

import httpx
import pytest

from dashboard_feed.__main__ import main

# Invented StopPoints in the shape of NaPTAN's national rail file (ATCO area 910):
# Alder Park ZZB, Alder Green ZZA, Cedar Vale ZZC (inactive) and Elm Road ZZD.
NAPTAN_EXCERPT = (
    Path(__file__).parent / "fixtures" / "naptan" / "naptan-910-excerpt.xml"
)


def recorded_naptan(request: httpx.Request) -> httpx.Response:
    """Serve the national rail stops as naptan.api.dft.gov.uk does."""
    if (
        request.url.host != "naptan.api.dft.gov.uk"
        or request.url.path != "/v1/access-nodes"
        or request.url.params.get("atcoAreaCodes") != "910"
        or request.url.params.get("dataFormat") != "xml"
    ):
        return httpx.Response(404)
    return httpx.Response(200, content=NAPTAN_EXCERPT.read_bytes())


def test_find_station_prints_each_matching_station_by_crs_code(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Given NaPTAN's national rail stops, two of them named Alder
    # When the operator runs find-station "alder"
    exit_code = main(
        ["find-station", "alder"], transport=httpx.MockTransport(recorded_naptan)
    )

    # Then it prints one line per station, CRS code then name, in CRS order
    assert exit_code == 0
    assert capsys.readouterr().out == (
        "ZZA  Alder Green Rail Station\nZZB  Alder Park Rail Station\n"
    )


def test_find_station_still_lists_an_inactive_station(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Given NaPTAN marks Cedar Vale inactive
    # When the operator runs find-station "Cedar Vale"
    exit_code = main(
        ["find-station", "Cedar Vale"], transport=httpx.MockTransport(recorded_naptan)
    )

    # Then it is listed as any other station
    assert exit_code == 0
    assert capsys.readouterr().out == "ZZC  Cedar Vale Rail Station\n"


def test_find_station_says_so_when_no_station_matches(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Given NaPTAN has no rail station matching "Nowhere"
    # When the operator runs find-station "Nowhere"
    exit_code = main(
        ["find-station", "Nowhere"], transport=httpx.MockTransport(recorded_naptan)
    )

    # Then it says so and exits 1
    assert exit_code == 1
    assert "Nowhere" in capsys.readouterr().err
