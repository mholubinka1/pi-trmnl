"""Look up the TfL stop ids and rail CRS codes that config.yml needs."""

import sys
import tempfile
from collections.abc import Iterator
from typing import Any

import httpx
from defusedxml import ElementTree

TFL_API = "https://api.tfl.gov.uk"
NAPTAN_API = "https://naptan.api.dft.gov.uk"
_NAPTAN_NS = "{http://www.naptan.org.uk/}"
_STOP_TYPES = {"NaptanPublicBusCoachTram", "NaptanMetroStation"}
_MODES = {"bus", "tram"}


def _bus_and_tram_stops(node: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield every bus stop and tram station in a StopPoint tree."""
    # Underground and DLR stations are metro stations too: keep only bus and tram.
    if node.get("stopType") in _STOP_TYPES and _MODES & set(node.get("modes", [])):
        yield node
    for child in node.get("children", []):
        yield from _bus_and_tram_stops(child)


def _towards(node: dict[str, Any]) -> str:
    """The first Towards value on the node or, failing that, its descendants."""
    for prop in node.get("additionalProperties", []):
        if prop["key"] == "Towards":
            return str(prop["value"])
    for child in node.get("children", []):
        if towards := _towards(child):
            return towards
    return ""


def find_stop(name: str, transport: httpx.BaseTransport | None) -> int:
    """Print one line per bus or tram stop matching name."""
    found = False
    with httpx.Client(base_url=TFL_API, transport=transport, timeout=10) as client:
        search = client.get(
            "/StopPoint/Search", params={"query": name, "modes": "bus,tram"}
        )
        search.raise_for_status()
        for match in search.json()["matches"]:
            response = client.get(f"/StopPoint/{match['id']}")
            response.raise_for_status()
            for stop in _bus_and_tram_stops(response.json()):
                found = True
                towards = _towards(stop)
                routes = ", ".join(line["name"] for line in stop.get("lines", []))
                print(
                    f"{stop['commonName']}  {stop.get('stopLetter', '')}  "
                    f"towards {towards}  routes {routes}  {stop['naptanId']}"
                )
    if not found:
        print(f"No bus or tram stop found matching {name!r}", file=sys.stderr)
        return 1
    return 0


def find_station(name: str, transport: httpx.BaseTransport | None) -> int:
    """Print the CRS code and name of each rail station whose name contains name."""
    stations: dict[str, str] = {}
    with (
        httpx.Client(base_url=NAPTAN_API, transport=transport, timeout=60) as client,
        tempfile.TemporaryFile() as xml_file,
    ):
        # The national file is ~27 MB: spool it to disk and parse it incrementally.
        with client.stream(
            "GET",
            "/v1/access-nodes",
            params={"dataFormat": "xml", "atcoAreaCodes": "910"},
        ) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                xml_file.write(chunk)
        xml_file.seek(0)
        for _, element in ElementTree.iterparse(xml_file, events=("end",)):
            if element.tag == f"{_NAPTAN_NS}AnnotatedRailRef":
                crs = element.findtext(f"{_NAPTAN_NS}CrsRef") or ""
                station = element.findtext(f"{_NAPTAN_NS}StationName") or ""
                if name.lower() in station.lower():
                    stations.setdefault(crs, station)
            elif element.tag == f"{_NAPTAN_NS}StopPoint":
                element.clear()
    for crs, station in sorted(stations.items()):
        print(f"{crs}  {station}")
    if not stations:
        print(f"No rail station found matching {name!r}", file=sys.stderr)
        return 1
    return 0
