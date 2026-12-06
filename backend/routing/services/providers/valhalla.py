"""Valhalla truck routing (keyless public server)."""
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

URL = "https://valhalla1.openstreetmap.de/route"
TIMEOUT_S = 20.0
LB_TO_METRIC_TON = 0.00045359237
# Valhalla expects gross vehicle weight, while the brief's risk rules use the cargo load.
TRACTOR_TRAILER_TARE_LB = 35_000


class ValhallaClient:
    def __init__(self, http: httpx.Client) -> None:
        self._http = http

    def route(self, waypoints: list[Point], load_lb: float, *, alternates: int, source: str) -> list[ProviderRoute]:
        """Truck routes through ``waypoints`` (``[origin, [via,] destination]``).

        Interior waypoints are "through" locations, so the truck does not stop or U-turn there.
        """
        locations = [{"lon": lon, "lat": lat} for lon, lat in waypoints]
        for location in locations[1:-1]:
            location["type"] = "through"
        body = {
            "locations": locations,
            "costing": "truck",
            "costing_options": {"truck": {"weight": round((load_lb + TRACTOR_TRAILER_TARE_LB) * LB_TO_METRIC_TON, 2)}},
            "alternates": alternates,
            "units": "miles",
            "directions_type": "maneuvers",
        }
        try:
            data = request_json(self._http, "POST", URL, json=body, service="Valhalla routing", timeout=TIMEOUT_S)
        except HttpStatusError as exc:
            raise NoRouteError(f"No truck route found between these points ({exc.reason}).") from exc
        trips = [data["trip"], *(alt["trip"] for alt in data.get("alternates", []))] if "trip" in data else []
        if not trips:
            raise UpstreamError("Valhalla routing returned no route.")
        return [parse_trip(trip, source) for trip in trips]


def parse_trip(trip: dict, source: str) -> ProviderRoute:
    """Stitch a Valhalla trip's legs into one shape plus timed maneuver segments."""
    points: list[Point] = []
    segments: list[Segment] = []
    road_miles: dict[str, float] = defaultdict(float)
    for leg in trip["legs"]:
        shape = decode_polyline(leg["shape"], precision=6)
        offset = max(len(points) - 1, 0)  # a later leg's first vertex is the previous leg's last
        if points:
            shape = shape[1:]
        for maneuver in leg["maneuvers"]:
            segments.append(
                Segment(maneuver["begin_shape_index"] + offset, maneuver["end_shape_index"] + offset, maneuver["time"])
            )
            for name in maneuver.get("street_names", [])[:1]:  # the first name is the primary one
                road_miles[name] += maneuver["length"]
        points.extend(shape)
    return ProviderRoute(
        source=source,
        points=points,
        distance_mi=float(trip["summary"]["length"]),
        segments=segments,
        roads=list(road_miles.items()),
    )
