from pathlib import Path

import httpx
import pytest

from dashboard_feed.__main__ import main

# Four real StopPoints cut from NaPTAN's national rail file (ATCO area 910).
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


def test_find_station_prints_the_stations_crs_code(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Given NaPTAN's national rail stops
    # When the operator runs find-station "Kent House"
    exit_code = main(
        ["find-station", "Kent House"], transport=httpx.MockTransport(recorded_naptan)
    )

    # Then it prints KTH
    assert exit_code == 0
    assert "KTH" in capsys.readouterr().out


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
