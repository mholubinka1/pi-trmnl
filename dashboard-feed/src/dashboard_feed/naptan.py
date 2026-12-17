"""Read the rail stations in NaPTAN's national rail file (ATCO area 910)."""

import re
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

import httpx
from defusedxml import ElementTree

from dashboard_feed.config import CRS_PATTERN

if TYPE_CHECKING:
    # Only the type: parsing goes through defusedxml.
    from xml.etree.ElementTree import Element  # nosec B405

NAPTAN_API = "https://naptan.api.dft.gov.uk"
_NS = "{http://www.naptan.org.uk/}"
_CRS = re.compile(CRS_PATTERN)


def is_crs(text: str) -> bool:
    """Whether text is a CRS code as config.yml accepts it: three upper-case letters."""
    return _CRS.fullmatch(text) is not None


@dataclass(frozen=True)
class RailStation:
    """One rail reference on a NaPTAN StopPoint. A StopPoint may carry several, and
    several StopPoints may share a CRS code."""

    crs: str
    name: str
    latitude: float
    longitude: float
    status: str

    @property
    def short_name(self) -> str:
        """The name without a trailing " Rail Station"."""
        return self.name.removesuffix(" Rail Station")

    @property
    def is_usable(self) -> bool:
        """Active, and with a valid CRS to ask a board for."""
        return self.status == "active" and is_crs(self.crs)


def rail_stations(transport: httpx.BaseTransport | None) -> Iterator[RailStation]:
    """Yield every rail station in the file, in file order. The download starts on
    the first iteration, which raises httpx.HTTPError if it fails."""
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
                yield from _stations(element)
                element.clear()


def _stations(stop_point: "Element") -> Iterator[RailStation]:
    """One station per rail reference on the StopPoint: most carry one, some none."""
    translation = f"{_NS}Place/{_NS}Location/{_NS}Translation/{_NS}"
    latitude = _coordinate(stop_point.findtext(f"{translation}Latitude"), 90)
    longitude = _coordinate(stop_point.findtext(f"{translation}Longitude"), 180)
    for rail_ref in stop_point.iter(f"{_NS}AnnotatedRailRef"):
        yield RailStation(
            crs=rail_ref.findtext(f"{_NS}CrsRef") or "",
            name=rail_ref.findtext(f"{_NS}StationName") or "",
            latitude=latitude,
            longitude=longitude,
            status=stop_point.get("Status", ""),
        )


def _coordinate(text: str | None, limit: float) -> float:
    """The coordinate, or NaN, which is no distance from anywhere, when it is
    missing, not a number, or beyond plus or minus limit."""
    try:
        value = float(text or "nan")
    except ValueError:
        return float("nan")
    return value if abs(value) <= limit else float("nan")
