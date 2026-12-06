"""Value types shared by the routing providers."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..geometry import Point
from ..profile import Segment


@dataclass
class ProviderRoute:
    """One route as returned by a routing provider, already stitched across legs."""

    source: str  # "valhalla" | "valhalla-via" | "osrm"
    points: list[Point]  # full-resolution (lon, lat) shape
    distance_mi: float  # the router's own length
    segments: list[Segment]  # timed shape segments (maneuvers / annotations)
    roads: list[tuple[str, float]] = field(default_factory=list)  # (raw road name, miles)
