from pathlib import Path

import httpx
import pytest

from dashboard_feed.__main__ import main

TFL_FIXTURES = Path(__file__).parent / "fixtures" / "tfl"

RECORDED = {
    "/StopPoint/Search/Example Station": "search-example-station.json",
    "/StopPoint/Search/Example": "search-example.json",
    "/StopPoint/490G00009999": "stoppoint-490G00009999.json",
    "/StopPoint/490G00009998": "stoppoint-490G00009998.json",
    "/StopPoint/490G00009997": "stoppoint-490G00009997.json",
    "/StopPoint/HUBEXA": "stoppoint-HUBEXA.json",
}


def recorded_tfl(request: httpx.Request) -> httpx.Response:
    """Serve TfL responses captured once from api.tfl.gov.uk, with names, ids, places
    and routes swapped for placeholders and coordinates removed."""
    fixture = RECORDED.get(request.url.path)
    if request.url.host != "api.tfl.gov.uk" or fixture is None:
        return httpx.Response(404)
    return httpx.Response(200, content=(TFL_FIXTURES / fixture).read_bytes())


def find_stop(name: str, capsys: pytest.CaptureFixture[str]) -> tuple[int, list[str]]:
    exit_code = main(["find-stop", name], transport=httpx.MockTransport(recorded_tfl))
    return exit_code, capsys.readouterr().out.splitlines()


def line_for(naptan_id: str, lines: list[str]) -> str:
    matches = [line for line in lines if naptan_id in line]
    assert len(matches) == 1, f"expected one line for {naptan_id} in {lines}"
    return matches[0]


def test_find_stop_lists_each_bus_stop_with_letter_towards_routes_and_naptan_id(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Given recorded TfL search results for "Example Station"
    # When the operator runs find-stop "Example Station"
    exit_code, lines = find_stop("Example Station", capsys)

    # Then it lists each bus stop with letter, towards, routes and NaPTAN id
    assert exit_code == 0
    southbound = line_for("490009999BA", lines)
    for detail in ("BA", "Northgate", "901", "902"):
        assert detail in southbound
    northbound = line_for("490009999BB", lines)
    for detail in ("BB", "Southgate", "901", "902"):
        assert detail in northbound


def test_find_stop_lists_the_tram_stop_found_through_its_interchange(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Given recorded TfL search results for "Example", which match the interchange
    # holding the tram stop as well as several bus stops
    # When the operator runs find-stop "Example"
    exit_code, lines = find_stop("Example", capsys)

    # Then the tram stop is listed with its towards, route and the NaPTAN id that
    # TfL arrivals are fetched by
    assert exit_code == 0
    tram = line_for("940GZZEXAMP", lines)
    for detail in ("Westgate", "Tram"):
        assert detail in tram
