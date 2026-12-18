"""Look up the TfL stop ids and rail CRS codes that config.yml needs."""

import sys

import httpx

from dashboard_feed.naptan import rail_stations
from dashboard_feed.stoppoints import TFL_API, bus_and_tram_stops, towards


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
            for stop in bus_and_tram_stops(response.json()):
                found = True
                stop_towards = towards(stop)
                routes = ", ".join(line["name"] for line in stop.get("lines", []))
                print(
                    f"{stop['commonName']}  {stop.get('stopLetter', '')}  "
                    f"towards {stop_towards}  routes {routes}  {stop['naptanId']}"
                )
    if not found:
        print(f"No bus or tram stop found matching {name!r}", file=sys.stderr)
        return 1
    return 0


def find_station(name: str, transport: httpx.BaseTransport | None) -> int:
    """Print the CRS code and name of each rail station whose name contains name."""
    stations: dict[str, str] = {}
    for station in rail_stations(transport):
        if name.lower() in station.name.lower():
            stations.setdefault(station.crs, station.name)
    for crs, station_name in sorted(stations.items()):
        print(f"{crs}  {station_name}")
    if not stations:
        print(f"No rail station found matching {name!r}", file=sys.stderr)
        return 1
    return 0
