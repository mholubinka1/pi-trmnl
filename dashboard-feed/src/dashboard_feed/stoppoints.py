"""Reading TfL StopPoint responses: the bus and tram stops in them."""

from collections.abc import Iterator
from typing import Any

TFL_API = "https://api.tfl.gov.uk"
STOPPOINT_URL = TFL_API + "/StopPoint/{naptan_id}"
_STOP_TYPES = {"NaptanPublicBusCoachTram", "NaptanMetroStation"}
_MODES = {"bus", "tram"}


def bus_and_tram_stops(node: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield every bus stop and tram station in a StopPoint tree."""
    # Underground and DLR stations are metro stations too: keep only bus and tram.
    if node.get("stopType") in _STOP_TYPES and _MODES & set(node.get("modes", [])):
        yield node
    for child in node.get("children", []):
        yield from bus_and_tram_stops(child)


def towards(node: dict[str, Any]) -> str:
    """The first Towards value on the node or, failing that, its descendants."""
    for prop in node.get("additionalProperties", []):
        if prop["key"] == "Towards":
            return str(prop["value"])
    for child in node.get("children", []):
        if value := towards(child):
            return value
    return ""
