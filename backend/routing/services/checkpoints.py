"""Pure checkpoint sampling along a route and the road each checkpoint owns."""
from __future__ import annotations

from dataclasses import dataclass

from .geometry import Point, point_at_mile
from .profile import Timeline

MIN_FINAL_GAP_MI = 0.05  # a destination closer than this to the last checkpoint is merged into it


@dataclass(frozen=True)
class Checkpoint:
    index: int
    mile: float
    lon: float
    lat: float
    elapsed_s: float  # seconds after departure on arrival (HOS rest included)
    owned_miles: float


def sample_miles(total_mi: float, interval_mi: float) -> list[float]:
    """Miles of the checkpoints: origin, every ``interval_mi``, then the destination."""
    miles = [0.0]
    step = 1
    while step * interval_mi < total_mi - MIN_FINAL_GAP_MI:
        miles.append(step * interval_mi)
        step += 1
    if total_mi > 0:
        miles.append(total_mi)
    return miles


def owned_miles(miles: list[float]) -> list[float]:
    """Road owned by each checkpoint: midpoint-to-previous through midpoint-to-next.

    The origin and destination own half a segment, so the values sum to the route length.
    """
    owned = []
    for i, mile in enumerate(miles):
        start = (miles[i - 1] + mile) / 2 if i > 0 else mile
        end = (mile + miles[i + 1]) / 2 if i < len(miles) - 1 else mile
        owned.append(end - start)
    return owned


def build_checkpoints(
    points: list[Point], cum: list[float], timeline: Timeline, interval_mi: float
) -> list[Checkpoint]:
    miles = sample_miles(cum[-1], interval_mi)
    owned = owned_miles(miles)
    checkpoints = []
    for i, mile in enumerate(miles):
        lon, lat = point_at_mile(points, cum, mile)
        checkpoints.append(Checkpoint(i, mile, lon, lat, timeline.elapsed_at(mile), owned[i]))
    return checkpoints
