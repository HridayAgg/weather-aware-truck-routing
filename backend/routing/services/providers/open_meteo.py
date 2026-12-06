"""Open-Meteo hourly forecast (keyless), batched, cached per grid cell and fetched in parallel."""
from __future__ import annotations

import logging
import math
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import httpx
from django.core.cache import BaseCache, caches

from ..errors import ForecastUnavailable, UpstreamError
from ..series import HourlySeries
from .http import HttpStatusError, request_json

logger = logging.getLogger(__name__)

URL = "https://api.open-meteo.com/v1/forecast"
TIMEOUT_S = 15.0
MAX_LOCATIONS_PER_REQUEST = 100
MAX_PARALLEL_REQUESTS = 4
CACHE_TTL_S = 30 * 60
HOURLY_FIELDS = "wind_speed_10m,wind_gusts_10m,rain,snowfall,precipitation,temperature_2m,weather_code"

Cell = tuple[float, float]  # snapped (lat, lon)


class OpenMeteoClient:
    def __init__(self, http: httpx.Client, cache: BaseCache | None = None) -> None:
        self._http = http
        self._cache = cache if cache is not None else caches["default"]

    def fetch(self, cells: Iterable[Cell], start_ts: int, end_ts: int) -> dict[Cell, HourlySeries]:
        """Hourly series for each snapped cell covering ``[start_ts, end_ts]`` (unix seconds, hour-aligned)."""
        unique = list(dict.fromkeys(cells))
        keys = {cell: _cache_key(cell, start_ts, end_ts) for cell in unique}
        cached = self._cache.get_many(list(keys.values()))
        result = {cell: cached[key] for cell, key in keys.items() if key in cached}
        missing = [cell for cell in unique if cell not in result]
        logger.info("weather cells: %d requested, %d cached, %d to fetch", len(unique), len(result), len(missing))

        if missing:
            chunk_count = math.ceil(len(missing) / MAX_LOCATIONS_PER_REQUEST)
            size = math.ceil(len(missing) / chunk_count)  # even chunks, so parallel requests finish together
            chunks = [missing[i : i + size] for i in range(0, len(missing), size)]
            with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL_REQUESTS, len(chunks))) as pool:
                fetched = list(pool.map(lambda chunk: self._fetch_chunk(chunk, start_ts, end_ts), chunks))
            fresh = {cell: series for chunk in fetched for cell, series in chunk.items()}
            self._cache.set_many({keys[cell]: series for cell, series in fresh.items()}, CACHE_TTL_S)
            result.update(fresh)
        return result

    def _fetch_chunk(self, chunk: list[Cell], start_ts: int, end_ts: int) -> dict[Cell, HourlySeries]:
        params = {
            "latitude": ",".join(f"{lat:.2f}" for lat, _ in chunk),
            "longitude": ",".join(f"{lon:.2f}" for _, lon in chunk),
            "hourly": HOURLY_FIELDS,
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
            "temperature_unit": "fahrenheit",
            "timeformat": "unixtime",
            "timezone": "GMT",
            "start_hour": _iso_hour(start_ts),
            "end_hour": _iso_hour(end_ts),
        }
        try:
            data = request_json(self._http, "GET", URL, params=params, service="Open-Meteo weather", timeout=TIMEOUT_S)
        except HttpStatusError as exc:
            if "out of allowed range" in exc.reason.lower():
                raise ForecastUnavailable("Forecast unavailable that far ahead") from exc
            raise
        entries = data if isinstance(data, list) else [data]  # one location comes back as a bare object
        if len(entries) != len(chunk):
            raise UpstreamError("Open-Meteo weather returned an unexpected number of locations.")
        return {cell: _parse_series(entry) for cell, entry in zip(chunk, entries)}


def _cache_key(cell: Cell, start_ts: int, end_ts: int) -> str:
    return f"om:{cell[0]:.2f}:{cell[1]:.2f}:{start_ts}:{end_ts}"


def _iso_hour(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%dT%H:%M")


def _parse_series(entry: dict) -> HourlySeries:
    try:
        hourly = entry["hourly"]
        return HourlySeries(
            times=tuple(int(t) for t in hourly["time"]),
            wind=tuple(hourly["wind_speed_10m"]),
            gust=tuple(hourly["wind_gusts_10m"]),
            rain=tuple(hourly["rain"]),
            snow=tuple(hourly["snowfall"]),
            temp=tuple(hourly["temperature_2m"]),
            code=tuple(hourly["weather_code"]),
        )
    except (KeyError, TypeError) as exc:
        raise UpstreamError("Open-Meteo weather returned incomplete data.") from exc
