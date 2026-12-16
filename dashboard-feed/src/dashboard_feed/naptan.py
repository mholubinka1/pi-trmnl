"""Read the rail stations in NaPTAN's national rail file (ATCO area 910)."""

import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

import httpx
from defusedxml import ElementTree

if TYPE_CHECKING:
    # Only the type: parsing goes through defusedxml.
    from xml.etree.ElementTree import Element  # nosec B405

NAPTAN_API = "https://naptan.api.dft.gov.uk"
_NS = "{http://www.naptan.org.uk/}"


@dataclass(frozen=True)
class RailStation:
    """One NaPTAN rail StopPoint: several may share a CRS code."""

    crs: str
    name: str
    latitude: float
    longitude: float
    status: str


def rail_stations(transport: httpx.BaseTransport | None) -> Iterator[RailStation]:
    """Yield every rail station in the file, in file order. Raises
    httpx.HTTPError when the download fails."""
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
            if element.tag == f"{_NS}StopPoint":
                if station := _station(element):
                    yield station
                element.clear()


def _station(stop_point: "Element") -> RailStation | None:
    """The station a StopPoint describes, or None if it has no rail reference."""
    rail_ref = stop_point.find(f".//{_NS}AnnotatedRailRef")
    if rail_ref is None:
        return None
    # A StopPoint without coordinates gets NaN, which is no distance from anywhere.
    translation = f"{_NS}Place/{_NS}Location/{_NS}Translation/{_NS}"
    return RailStation(
        crs=rail_ref.findtext(f"{_NS}CrsRef") or "",
        name=rail_ref.findtext(f"{_NS}StationName") or "",
        latitude=float(stop_point.findtext(f"{translation}Latitude") or "nan"),
        longitude=float(stop_point.findtext(f"{translation}Longitude") or "nan"),
        status=stop_point.get("Status", ""),
    )
