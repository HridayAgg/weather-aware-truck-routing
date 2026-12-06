"""OSRM demo server: fallback router when Valhalla is unavailable."""
from __future__ import annotations

import logging
from collections import defaultdict

import httpx

from ..errors import NoRouteError, UpstreamError
from ..geometry import Point, decode_polyline
from ..profile import Segment
from .http import HttpStatusError, request_json
from .types import ProviderRoute

logger = logging.getLogger(__name__)

URL = "https://router.project-osrm.org/route/v1/driving/{coords}"
TIMEOUT_S = 20.0
METERS_PER_MILE = 1609.344


class OsrmClient:
    def __init__(self, http: httpx.Client) -> None:
        self._http = http

    def route(self, waypoints: list[Point], *, alternatives: bool) -> list[ProviderRoute]:
        coords = ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat in waypoints)
        params = {
            "alternatives": "3" if alternatives else "false",
            "overview": "full",
            "geometries": "polyline6",
            "annotations": "duration,distance",
            "steps": "true",
        }
        try:
            data = request_json(self._http, "GET", URL.format(coords=coords), params=params, service="OSRM routing", timeout=TIMEOUT_S)
        except HttpStatusError as exc:
            raise NoRouteError(f"No route found between these points ({exc.reason}).") from exc
        if data.get("code") == "NoRoute":
            raise NoRouteError("No route found between these points.")
        if data.get("code") != "Ok" or not data.get("routes"):
            raise UpstreamError("OSRM routing returned no route.")
        return [parse_route(route) for route in data["routes"]]


def parse_route(route: dict) -> ProviderRoute:
    points = decode_polyline(route["geometry"], precision=6)
    segments: list[Segment] = []
    road_miles: dict[str, float] = defaultdict(float)
    index = 0
    for leg in route["legs"]:
        durations = leg.get("annotation", {}).get("duration", [])
        segments.extend(Segment(index + i, index + i + 1, seconds) for i, seconds in enumerate(durations))
        index += len(durations)
        for step in leg.get("steps", []):
            name = (step.get("ref") or step.get("name") or "").split(";")[0].strip()
            if name:
                road_miles[name] += step["distance"] / METERS_PER_MILE
    if index != len(points) - 1:  # annotations do not line up with the shape: spread the total time
        segments = [Segment(0, len(points) - 1, float(route["duration"]))]
    return ProviderRoute(
        source="osrm",
        points=points,
        distance_mi=route["distance"] / METERS_PER_MILE,
        segments=segments,
        roads=list(road_miles.items()),
    )
