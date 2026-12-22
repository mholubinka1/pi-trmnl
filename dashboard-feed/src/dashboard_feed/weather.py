"""The forecast and air quality from Open-Meteo."""

import asyncio
import datetime
import logging
import math
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

import httpx

from dashboard_feed.postcode import Coordinates

logger = logging.getLogger(__name__)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
OPEN_METEO_DEADLINE_SECONDS = 15

# The European AQI bands, by the highest index in each; above the last is the worst.
_AIR_BANDS = (
    (20, "Good"),
    (40, "Fair"),
    (60, "Moderate"),
    (80, "Poor"),
    (100, "Very poor"),
)

# The grains/m³ from which each pollen type is Moderate, High and Very high; any less,
# but not none, is Low. Grass and birch are UK levels (University of Worcester). The
# rest are MeteoSwiss's, which are for daily means, though Open-Meteo gives the current
# value; it has none for olive, which borrows alder's.
_POLLEN_STARTS = {
    "grass": (30, 50, 150),
    "birch": (40, 80, 200),
    "alder": (11, 70, 250),
    "olive": (11, 70, 250),
    "mugwort": (6, 15, 50),
    "ragweed": (6, 11, 40),
}
_POLLEN_LEVELS = ("Low", "Moderate", "High", "Very high")


class AirQuality(NamedTuple):
    """The air now; each is None when unknown, pollen also when there is none."""

    band: str | None = None
    pollen: dict[str, str] | None = None


# The WMO weather codes Open-Meteo reports, by the icon each is shown as.
_ICONS = {
    0: "clear",
    **dict.fromkeys((1, 2), "partly_cloudy"),
    3: "cloudy",
    **dict.fromkeys((45, 48), "fog"),
    **dict.fromkeys((51, 53, 55, 56, 57), "drizzle"),
    **dict.fromkeys((61, 63, 65, 66, 67, 80, 81, 82), "rain"),
    **dict.fromkeys((71, 73, 75, 77, 85, 86), "snow"),
    **dict.fromkeys((95, 96, 99), "thunder"),
}


# The words each WMO weather code is shown as.
_CONDITIONS = {
    0: "Clear",
    1: "Mostly clear",
    2: "Partly cloudy",
    3: "Cloudy",
    45: "Fog",
    48: "Freezing fog",
    51: "Light drizzle",
    53: "Drizzle",
    55: "Heavy drizzle",
    56: "Icy drizzle",
    57: "Icy drizzle",
    61: "Light rain",
    63: "Rain",
    65: "Heavy rain",
    66: "Freezing rain",
    67: "Freezing rain",
    71: "Light snow",
    73: "Snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Light showers",
    81: "Showers",
    82: "Heavy showers",
    85: "Snow showers",
    86: "Snow showers",
    95: "Thunder",
    96: "Thunder, hail",
    99: "Thunder, hail",
}


def _icon(code: int, is_day: bool = True) -> str:
    """The icon for a WMO weather code; clear nights have their own. Raises
    KeyError on a code Open-Meteo does not document."""
    icon = _ICONS[code]
    return "clear_night" if icon == "clear" and not is_day else icon


def _is_wet(icon: str) -> bool:
    """Whether an icon is drizzle, rain or thunder; snow is not wet."""
    return icon in ("drizzle", "rain", "thunder")


def _rain_pct(rain: float | None) -> int | None:
    """The chance of rain as a whole percentage, or None when Open-Meteo has none.
    Raises ValueError outside 0-100, which the schema would refuse."""
    if rain is None:
        return None
    if not 0 <= rain <= 100:
        raise ValueError("chance of rain is not a percentage")
    return round(rain)


def _whole(reading: float | None) -> int | None:
    """An index or a pollen count in whole numbers, a half rounded up as readers expect,
    or None when Open-Meteo has none. Raises ValueError below 0, which no real reading is.
    """
    if reading is None:
        return None
    if reading < 0:
        raise ValueError("reading is below zero")
    return math.floor(reading + 0.5)


def _local_times(times: list[str], timezone: ZoneInfo) -> list[datetime.datetime]:
    """Open-Meteo's hourly local times, which carry no offset, in the zone. The
    autumn's repeated hour is listed twice: the second listing is its later pass."""
    seen: set[str] = set()
    zoned = []
    for time in times:
        zoned.append(
            datetime.datetime.fromisoformat(time).replace(
                tzinfo=timezone, fold=int(time in seen)
            )
        )
        seen.add(time)
    return zoned


def _forecast(body: dict[str, Any], timezone: ZoneInfo) -> dict[str, Any]:
    """The reply in the schema's shape. Raises on anything unexpected, so the
    boundary marks the forecast unavailable."""
    current, daily = body["current"], body["daily"]
    days = [
        {
            # fromisoformat refuses a date with a time; isoformat() writes any date it
            # accepts in the schema's YYYY-MM-DD form.
            "date": datetime.date.fromisoformat(date).isoformat(),
            "high_c": round(high),
            "low_c": round(low),
            "rain_pct": _rain_pct(rain),
            "icon": _icon(code),
            "conditions": _CONDITIONS[code],
        }
        for date, high, low, rain, code in zip(
            daily["time"],
            daily["temperature_2m_max"],
            daily["temperature_2m_min"],
            daily["precipitation_probability_max"],
            daily["weather_code"],
            strict=True,
        )
    ]
    hourly = body["hourly"]
    hours = [
        {
            "time": time,
            "temp_c": round(temp),
            "rain_pct": _rain_pct(rain),
            "code": code,
            "conditions": _CONDITIONS[code],
            "wet": _is_wet(_icon(code)),
        }
        for time, temp, rain, code in zip(
            _local_times(hourly["time"], timezone),
            hourly["temperature_2m"],
            hourly["precipitation_probability"],
            hourly["weather_code"],
            strict=True,
        )
    ]
    return {
        "hours": hours,
        "current": {
            "temp_c": round(current["temperature_2m"]),
            "icon": _icon(current["weather_code"], bool(current["is_day"])),
            "conditions": _CONDITIONS[current["weather_code"]],
        },
        "days": days,
        # By date, so a forecast kept past midnight has the new day's.
        "uv_index": {
            day["date"]: _whole(uv)
            for day, uv in zip(days, daily["uv_index_max"], strict=True)
        },
    }


def _place(coordinates: Coordinates, timezone: ZoneInfo) -> dict[str, Any]:
    """Where and in which zone Open-Meteo is asked about; two decimals, to keep the
    home address vague."""
    return {
        "latitude": round(coordinates.latitude, 2),
        "longitude": round(coordinates.longitude, 2),
        "timezone": timezone.key,
    }


def _failure(error: Exception) -> str:
    """What went wrong, without the request URL, which holds the home location."""
    reason = type(error).__name__
    if isinstance(error, httpx.HTTPStatusError):
        reason += f" {error.response.status_code}"
    return reason


def _air_band(aqi: int | None) -> str | None:
    """The European AQI's band, or None when Open-Meteo has no index."""
    if aqi is None:
        return None
    return next((band for top, band in _AIR_BANDS if aqi <= top), "Extremely poor")


def _pollen(current: dict[str, Any]) -> dict[str, str] | None:
    """The pollen type at the highest level (of two at that level, the one with more
    grains), or None when every type is absent or rounds to 0 grains."""
    found = []
    for kind, starts in _POLLEN_STARTS.items():
        reading = current.get(f"{kind}_pollen")
        if grains := _whole(reading):
            found.append((sum(grains >= start for start in starts), reading, kind))
    if not found:
        return None
    level, _, kind = max(found, key=lambda pollen: pollen[:2])
    return {"type": kind, "level": _POLLEN_LEVELS[level]}


async def fetch_air_quality(
    client: httpx.AsyncClient, coordinates: Coordinates, timezone: ZoneInfo
) -> AirQuality:
    """The current European AQI band and pollen, both unknown on any failure."""
    try:
        async with asyncio.timeout(OPEN_METEO_DEADLINE_SECONDS):
            response = await client.get(
                AIR_QUALITY_URL,
                params={
                    **_place(coordinates, timezone),
                    "current": ",".join(
                        ["european_aqi", *(f"{kind}_pollen" for kind in _POLLEN_STARTS)]
                    ),
                },
            )
            response.raise_for_status()
            current = response.json()["current"]
            return AirQuality(
                _air_band(_whole(current["european_aqi"])), _pollen(current)
            )
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # The boundary: an air-quality failure must not 500 the whole document.
        logger.warning("Air quality and pollen unavailable: %s", _failure(error))
        return AirQuality()


async def fetch_forecast(
    client: httpx.AsyncClient,
    coordinates: Coordinates,
    days: int,
    timezone: ZoneInfo,
) -> dict[str, Any] | None:
    """The current conditions and daily forecast, or None on any failure."""
    try:
        async with asyncio.timeout(OPEN_METEO_DEADLINE_SECONDS):
            response = await client.get(
                FORECAST_URL,
                params={
                    **_place(coordinates, timezone),
                    # Two days at least, so the Overnight after this evening has its hours.
                    "forecast_days": max(days, 2),
                    "current": "temperature_2m,weather_code,is_day",
                    "hourly": "temperature_2m,precipitation_probability,weather_code",
                    "daily": (
                        "weather_code,temperature_2m_max,temperature_2m_min,"
                        "precipitation_probability_max,uv_index_max"
                    ),
                },
            )
            response.raise_for_status()
            forecast = _forecast(response.json(), timezone)
            return {**forecast, "days": forecast["days"][:days]}
    except Exception as error:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # The boundary: a forecast failure must not 500 the whole document.
        logger.warning("Forecast unavailable: %s", _failure(error))
        return None


def _later(time: datetime.datetime, than: datetime.datetime) -> bool:
    """Whether time is after than, as instants: same-zone comparison goes by the
    wall clock and ignores fold, so it misorders the autumn's repeated hour."""
    return time.astimezone(datetime.UTC) > than.astimezone(datetime.UTC)


# The parts of the day in order, each starting on a multiple of six local hours.
_PART_NAMES = ("Overnight", "Morning", "Afternoon", "Evening")
_PART_HOURS = 6


def _part(
    name: str, start: datetime.datetime, covered: list[dict[str, Any]]
) -> dict[str, Any]:
    """A part of the day starting at start, over the hourly slots it still covers."""
    top = max(covered, key=lambda hour: hour["code"])["code"]
    rains = [hour["rain_pct"] for hour in covered if hour["rain_pct"] is not None]
    # Wall-clock arithmetic: aware datetimes in one zone add by the clock, so a part
    # across a clock change still ends on its boundary.
    end = start + datetime.timedelta(hours=_PART_HOURS)
    return {
        "name": name,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "high_c": max(hour["temp_c"] for hour in covered),
        "rain_pct": max(rains, default=None),
        "icon": _icon(top),
        "conditions": _CONDITIONS[top],
    }


def _parts(hours: list[dict[str, Any]], now: datetime.datetime) -> list[dict[str, Any]]:
    """Today's parts of the day: the one now and up to the next two, ending at the
    Overnight that follows the Evening. Each covers only its hourly slots not yet
    over, and a part with none is left out."""
    now_utc = now.astimezone(datetime.UTC)
    slots: dict[tuple[datetime.date, int], list[dict[str, Any]]] = {}
    for hour in hours:
        time = hour["time"]
        if time.astimezone(datetime.UTC) + datetime.timedelta(hours=1) > now_utc:
            slots.setdefault((time.date(), time.hour // _PART_HOURS), []).append(hour)
    parts = []
    day, index = now.date(), now.hour // _PART_HOURS
    for _ in range(3):
        if covered := slots.get((day, index)):
            start = datetime.datetime.combine(
                day, datetime.time(index * _PART_HOURS), tzinfo=now.tzinfo
            )
            parts.append(_part(_PART_NAMES[index], start, covered))
        if index == 0:  # the Overnight ends today
            break
        index = (index + 1) % len(_PART_NAMES)
        if index == 0:
            day += datetime.timedelta(days=1)
    return parts


def render_weather(
    forecast: dict[str, Any] | None,
    fetched_at: datetime.datetime | None,
    stale: bool,
    now: datetime.datetime,
    air: AirQuality,
) -> dict[str, Any]:
    """The weather in the schema's shape; None forecast renders it unavailable;
    stale marks a forecast the latest fetch failed to replace; air is the latest
    round's, whatever the forecast did."""
    today = now.date().isoformat()
    # The rain stop belongs to the forecast: the first dry slot after its fetch, that day.
    rain_stops = None
    if forecast and fetched_at and _is_wet(forecast["current"]["icon"]):
        rain_stops = next(
            (
                hour["time"]
                for hour in forecast["hours"]
                if _later(hour["time"], fetched_at)
                and hour["time"].date() == fetched_at.date()
                and not hour["wet"]
            ),
            None,
        )
    rain_stops_at = (
        rain_stops.isoformat() if rain_stops and _later(rain_stops, now) else None
    )
    return {
        "status": "available" if forecast is not None else "unavailable",
        "fetched_at": fetched_at.isoformat() if fetched_at else None,
        "stale": stale,
        "current": forecast["current"] if forecast else None,
        # A forecast kept past midnight, or kept stale, still lists days now past.
        "days": (
            [day for day in forecast["days"] if day["date"] >= today]
            if forecast
            else []
        ),
        "parts": _parts(forecast["hours"], now) if forecast else [],
        "rain_stops_at": rain_stops_at,
        "uv_index": forecast["uv_index"].get(today) if forecast else None,
        "air_quality": air.band,
        "pollen": air.pollen,
    }
