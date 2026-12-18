"""Home's weather panel: today's weather where the user said they are (ADR 0101).

Nothing leaves Enzo until the user presses Share your location: the app then sends the browser's
coordinates, rounded here to about a kilometre, and Enzo keeps them in ``home.json``. Enzo asks
Open-Meteo (free, no key) for the current weather at those coordinates, at most every half hour.
Forgetting the location deletes it, and the panel asks again.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import httpx2

from enzo.home.state import load, save
from enzo.panels.blocks import Block, Summary, Tile, Tiles

log = logging.getLogger("enzo.home.weather")

FORECAST = "https://api.open-meteo.com/v1/forecast"
#: How long one answer is shown before Enzo asks again.
FRESH_S = 30 * 60
#: After Open-Meteo did not answer, Home says so for this long before Enzo asks again.
RETRY_S = 5 * 60
#: Two decimals is about a kilometre: enough for the weather, not a street address.
PLACES = 2

type Unit = Literal["fahrenheit", "celsius"]

#: WMO weather codes, as Open-Meteo returns them, in plain words.
CODES: dict[int, str] = {
    0: "Clear",
    1: "Mostly clear",
    2: "Partly cloudy",
    3: "Cloudy",
    45: "Fog",
    48: "Fog",
    51: "Light drizzle",
    53: "Drizzle",
    55: "Heavy drizzle",
    56: "Freezing drizzle",
    57: "Freezing drizzle",
    61: "Light rain",
    63: "Rain",
    65: "Heavy rain",
    66: "Freezing rain",
    67: "Freezing rain",
    71: "Light snow",
    73: "Snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Showers",
    81: "Showers",
    82: "Heavy showers",
    85: "Snow showers",
    86: "Snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm",
    99: "Thunderstorm",
}


@dataclass(frozen=True)
class Place:
    latitude: float
    longitude: float
    unit: Unit


class WeatherError(Exception):
    """Open-Meteo did not answer, or answered with something Enzo cannot read."""


def read_place(config_dir: Path) -> Place | None:
    raw = load(config_dir).get("weather")
    if not isinstance(raw, dict):
        return None
    lat, lon, unit = raw.get("latitude"), raw.get("longitude"), raw.get("unit")
    if not (isinstance(lat, int | float) and isinstance(lon, int | float)):
        return None
    if isinstance(lat, bool) or isinstance(lon, bool) or unit not in ("fahrenheit", "celsius"):
        return None
    return Place(float(lat), float(lon), unit)


def keep_place(config_dir: Path, latitude: float, longitude: float, unit: Unit) -> Place:
    place = Place(round(latitude, PLACES), round(longitude, PLACES), unit)
    record = load(config_dir)
    record["weather"] = {"latitude": place.latitude, "longitude": place.longitude, "unit": unit}
    save(config_dir, record)
    return place


def forget_place(config_dir: Path) -> None:
    record = load(config_dir)
    if record.pop("weather", None) is not None:
        save(config_dir, record)


class Weather:
    """Reads Open-Meteo, and keeps each answer for half an hour."""

    def __init__(
        self, http: httpx2.AsyncClient, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._http = http
        self._clock = clock
        self._kept: dict[Place, tuple[float, list[Block] | WeatherError]] = {}
        self._lock = asyncio.Lock()

    async def blocks(self, place: Place) -> list[Block]:
        """The panel's blocks; raises ``WeatherError`` (kept for a few minutes, so a Home that
        redraws every second does not ask again each time)."""
        async with self._lock:
            kept = self._kept.get(place)
            if kept is not None:
                at, made = kept
                if self._clock() - at < (RETRY_S if isinstance(made, WeatherError) else FRESH_S):
                    if isinstance(made, WeatherError):
                        raise made
                    return made
            try:
                made = _blocks(await self._read(place), place.unit)
            except WeatherError as exc:
                self._kept = {place: (self._clock(), exc)}
                raise
            self._kept = {place: (self._clock(), made)}  # one place at a time
            return made

    async def _read(self, place: Place) -> dict[str, Any]:
        query: dict[str, str | int | float] = {
            "latitude": place.latitude,
            "longitude": place.longitude,
            "current": "temperature_2m,apparent_temperature,weather_code",
            "daily": "sunset",
            "timezone": "auto",
            "forecast_days": 1,
            "temperature_unit": place.unit,
        }
        try:
            r = await self._http.get(FORECAST, params=query, timeout=8.0)
            r.raise_for_status()
            body = r.json()
        except (httpx2.HTTPError, ValueError) as exc:
            log.info("weather: Open-Meteo did not answer: %s", type(exc).__name__)
            raise WeatherError("The weather service did not answer.") from None
        if not isinstance(body, dict):
            raise WeatherError("The weather service sent something Enzo cannot read.")
        return body


def _blocks(body: dict[str, Any], unit: Unit) -> list[Block]:
    raw = body.get("current")
    current: dict[str, Any] = raw if isinstance(raw, dict) else {}
    now = current.get("temperature_2m")
    if not isinstance(now, int | float) or isinstance(now, bool):
        raise WeatherError("The weather service sent something Enzo cannot read.")
    degree = "°F" if unit == "fahrenheit" else "°C"
    temp = round(now)
    code = current.get("weather_code")
    words = CODES.get(code, "Weather") if isinstance(code, int) else "Weather"
    tiles = [Tile(value=f"{temp}{degree}", label=words)]
    feels = current.get("apparent_temperature")
    if isinstance(feels, int | float) and not isinstance(feels, bool):
        tiles.append(Tile(value=f"{round(feels)}{degree}", label="Feels like"))
    if (sunset := _sunset(body.get("daily"))) is not None:
        tiles.append(Tile(value=sunset, label="Sunset"))
    return [
        Summary(type="summary", text=f"{words}, **{temp}{degree}** now."),
        Tiles(type="tiles", tiles=tiles),
    ]


def _sunset(daily: object) -> str | None:
    if not isinstance(daily, dict):
        return None
    times = daily.get("sunset")
    if not isinstance(times, list) or not times or not isinstance(times[0], str):
        return None
    try:
        at = datetime.fromisoformat(times[0])  # local to the place (timezone=auto)
    except ValueError:
        return None
    return f"{at:%-I:%M %p}"
