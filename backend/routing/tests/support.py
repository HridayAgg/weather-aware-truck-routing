"""Test helpers: polyline encoding, fixture loading and an offline httpx transport."""
from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx

from routing.services.providers.open_meteo import OpenMeteoClient
from routing.services.providers.osrm import OsrmClient
from routing.services.providers.valhalla import ValhallaClient
from routing.services.routes import RouteFinder

FIXTURES = Path(__file__).parent / "fixtures"
FIXTURE_WEATHER_START = 1796544000  # 2026-12-06T08:00:00Z, first hour of open_meteo_cell.json


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def encode_polyline(points: list[tuple[float, float]], precision: int = 6) -> str:
    """Encode ``(lon, lat)`` pairs as a Google-style polyline (inverse of decode_polyline)."""
    factor = 10**precision
    out, last_lat, last_lon = [], 0, 0
    for lon, lat in points:
        ilat, ilon = round(lat * factor), round(lon * factor)
        for delta in (ilat - last_lat, ilon - last_lon):
            value = ~(delta << 1) if delta < 0 else delta << 1
            while value >= 0x20:
                out.append(chr((0x20 | (value & 0x1F)) + 63))
                value >>= 5
            out.append(chr(value + 63))
        last_lat, last_lon = ilat, ilon
    return "".join(out)


class FakeUpstreams:
    """Serves recorded Valhalla / Open-Meteo responses through ``httpx.MockTransport``.

    ``alternates`` trims the recorded alternates so tests can force the via top-up,
    ``wind_mph`` pins the wind at every hour, ``time_scale`` stretches maneuver times,
    and ``failures`` makes Open-Meteo answer with those HTTP statuses before succeeding.
    """

    def __init__(self, *, alternates: int = 2, wind_mph: float | None = None, time_scale: float = 1.0, weather_status: int = 200) -> None:
        self.primary = load_fixture("valhalla_primary.json")
        self.primary["alternates"] = self.primary["alternates"][:alternates]
        self.via = load_fixture("valhalla_via.json")
        for trip in (self.primary["trip"], *(a["trip"] for a in self.primary["alternates"]), self.via["trip"]):
            for leg in trip["legs"]:
                for maneuver in leg["maneuvers"]:
                    maneuver["time"] *= time_scale
        self.weather = load_fixture("open_meteo_cell.json")
        hourly = self.weather["hourly"]
        if wind_mph is not None:
            hourly["wind_speed_10m"] = [wind_mph] * len(hourly["wind_speed_10m"])
        self.weather_status = weather_status
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host = request.url.host
        if host == "valhalla1.openstreetmap.de":
            body = json.loads(request.content)
            return httpx.Response(200, json=self.primary if len(body["locations"]) == 2 else self.via)
        if host == "api.open-meteo.com":
            if self.weather_status != 200:
                return httpx.Response(self.weather_status, json={"error": True, "reason": "boom"})
            lats = request.url.params["latitude"].split(",")
            lons = request.url.params["longitude"].split(",")
            entries = []
            hourly = self._hourly_for(request.url.params["start_hour"], request.url.params["end_hour"])
            for lat, lon in zip(lats, lons):
                entry = copy.deepcopy(self.weather)
                entry["hourly"] = hourly
                entry["latitude"], entry["longitude"] = float(lat), float(lon)
                entries.append(entry)
            return httpx.Response(200, json=entries if len(entries) > 1 else entries[0])
        return httpx.Response(404, json={"error": f"unexpected host {host}"})

    def _hourly_for(self, start_hour: str, end_hour: str) -> dict:
        """Recorded hourly arrays repeated to cover exactly the requested ``start_hour..end_hour``."""
        start = int(datetime.fromisoformat(start_hour).replace(tzinfo=UTC).timestamp())
        end = int(datetime.fromisoformat(end_hour).replace(tzinfo=UTC).timestamp())
        source = self.weather["hourly"]
        count = (end - start) // 3600 + 1
        hourly = {"time": [start + 3600 * i for i in range(count)]}
        for name, values in source.items():
            if name != "time":
                hourly[name] = [values[i % len(values)] for i in range(count)]
        return hourly

    def count(self, host: str) -> int:
        return sum(1 for r in self.requests if r.url.host == host)

    def services(self) -> tuple[RouteFinder, OpenMeteoClient, httpx.Client]:
        http = httpx.Client(transport=httpx.MockTransport(self.handler))
        finder = RouteFinder(ValhallaClient(http), OsrmClient(http))
        return finder, OpenMeteoClient(http), http


# Frozen clock matching the recorded weather window.
NOW_ISO = "2026-12-06T08:30:00Z"
DEPARTURE_ISO = "2026-12-06T09:00:00Z"


def plan_payload(**overrides) -> dict:
    """A valid ``POST /api/plan`` body (Chicago -> Indianapolis, matching the fixtures)."""
    body = {
        "origin": {"lat": 41.8781, "lon": -87.6298, "label": "Chicago, IL"},
        "destination": {"lat": 39.7684, "lon": -86.1581, "label": "Indianapolis, IN"},
        "departure": DEPARTURE_ISO,
        "load_lb": 38000,
        "interval_miles": 25,
        "hos": False,
    }
    body.update(overrides)
    return body
