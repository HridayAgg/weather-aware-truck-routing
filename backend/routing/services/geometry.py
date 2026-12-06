"""Pure geometry helpers: polylines, distances, sampling, corridors and Mercator grids.

Points are ``(lon, lat)`` tuples throughout, matching GeoJSON and the API.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass

Point = tuple[float, float]

EARTH_RADIUS_MI = 3958.7613
MI_PER_DEG_LAT = 69.0
MAX_MERCATOR_LAT = 85.0
MIN_VIA_FRACTION = 0.02


# --------------------------------------------------------------------------- polylines


def decode_polyline(encoded: str, precision: int = 6) -> list[Point]:
    """Decode a Google/Valhalla/OSRM encoded polyline into ``(lon, lat)`` pairs."""
    factor = 10.0**precision
    points: list[Point] = []
    index = lat = lon = 0
    while index < len(encoded):
        deltas = []
        for _ in range(2):
            result = shift = 0
            while True:
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lon += deltas[1]
        points.append((lon / factor, lat / factor))
    return points


def haversine_mi(a: Point, b: Point) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_MI * math.asin(min(1.0, math.sqrt(h)))


def cumulative_miles(points: list[Point]) -> list[float]:
    """Running distance in miles at every vertex (first value is 0)."""
    cum = [0.0]
    for prev, cur in zip(points, points[1:]):
        cum.append(cum[-1] + haversine_mi(prev, cur))
    return cum


def scale_cumulative(cum: list[float], total: float) -> list[float]:
    """Rescale a cumulative-distance array so it ends at ``total`` (e.g. the router's length)."""
    if not cum or cum[-1] <= 0:
        return list(cum)
    factor = total / cum[-1]
    return [d * factor for d in cum]


def point_at_mile(points: list[Point], cum: list[float], mile: float) -> Point:
    """Linearly interpolate the position ``mile`` miles along the polyline (clamped)."""
    if mile <= 0:
        return points[0]
    if mile >= cum[-1]:
        return points[-1]
    i = bisect_right(cum, mile) - 1
    span = cum[i + 1] - cum[i]
    t = (mile - cum[i]) / span if span > 0 else 0.0
    (lon1, lat1), (lon2, lat2) = points[i], points[i + 1]
    return (lon1 + (lon2 - lon1) * t, lat1 + (lat2 - lat1) * t)


def sample_along(points: list[Point], cum: list[float], spacing_mi: float) -> list[Point]:
    """Points every ``spacing_mi`` along the line, always including both ends."""
    total = cum[-1]
    count = max(1, math.ceil(total / spacing_mi))
    return [point_at_mile(points, cum, min(total, i * spacing_mi)) for i in range(count)] + [points[-1]]


def simplify(points: list[Point], tolerance_deg: float) -> list[int]:
    """Douglas-Peucker; returns the sorted indices of the vertices to keep."""
    n = len(points)
    if n <= 2:
        return list(range(n))
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        lo, hi = stack.pop()
        far_index, far_dist = -1, tolerance_deg
        for i in range(lo + 1, hi):
            d = _segment_distance(points[i], points[lo], points[hi])
            if d > far_dist:
                far_index, far_dist = i, d
        if far_index != -1:
            keep[far_index] = True
            stack.append((lo, far_index))
            stack.append((far_index, hi))
    return [i for i, flag in enumerate(keep) if flag]


def _segment_distance(p: Point, a: Point, b: Point) -> float:
    """Planar distance (degrees) from ``p`` to segment ``a-b``."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length_sq))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


# --------------------------------------------------------------------------- proximity


class PointIndex:
    """Spatial hash answering "is any indexed point within ``radius_mi`` of here?"."""

    def __init__(self, points: list[Point], radius_mi: float) -> None:
        self.radius_mi = radius_mi
        max_lat = min(MAX_MERCATOR_LAT, max((abs(p[1]) for p in points), default=0.0))
        self._dlat = radius_mi / MI_PER_DEG_LAT
        # Widest lon cell at the highest latitude present, so a 3x3 neighbourhood always covers the radius.
        self._dlon = radius_mi / (MI_PER_DEG_LAT * math.cos(math.radians(max_lat)))
        self._cells: dict[tuple[int, int], list[Point]] = defaultdict(list)
        for point in points:
            self._cells[self._key(point)].append(point)

    def _key(self, p: Point) -> tuple[int, int]:
        return (math.floor(p[0] / self._dlon), math.floor(p[1] / self._dlat))

    def any_within(self, p: Point) -> bool:
        cx, cy = self._key(p)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for q in self._cells.get((cx + dx, cy + dy), ()):
                    if haversine_mi(p, q) <= self.radius_mi:
                        return True
        return False


def overlap_fraction(
    candidate: list[Point],
    candidate_cum: list[float],
    existing: list[Point],
    existing_cum: list[float],
    radius_mi: float = 1.5,
) -> float:
    """Share of the candidate's sampled points that lie within ``radius_mi`` of the existing route."""
    index = PointIndex(sample_along(existing, existing_cum, 0.5), radius_mi)
    samples = sample_along(candidate, candidate_cum, 3.0)
    return sum(1 for p in samples if index.any_within(p)) / len(samples)


def via_point(origin: Point, destination: Point, fraction: float) -> Point:
    """Midpoint pushed sideways by ``fraction`` of the straight-line distance.

    Positive fractions go to the left of the direction of travel, negative to the right.
    """
    mid_lon = (origin[0] + destination[0]) / 2
    mid_lat = (origin[1] + destination[1]) / 2
    cos_lat = math.cos(math.radians(mid_lat))
    dx = (destination[0] - origin[0]) * cos_lat
    dy = destination[1] - origin[1]
    norm = math.hypot(dx, dy)
    perp_x, perp_y = -dy / norm, dx / norm
    offset_deg = fraction * haversine_mi(origin, destination) / MI_PER_DEG_LAT
    return (mid_lon + perp_x * offset_deg / cos_lat, mid_lat + perp_y * offset_deg)


def via_fractions(fractions: tuple[float, ...], straight_mi: float, max_path_mi: float | None) -> list[float]:
    """Clamp via offsets so ``origin -> via -> destination`` stays within ``max_path_mi`` as the crow flies.

    Routers cap the straight-line length of a request (Valhalla: 1500 km). Offsets that
    would exceed it are shrunk to the largest allowed value; duplicates collapse and
    anything under 2% of the trip is dropped because it would not change the route.
    """
    if max_path_mi is None:
        return list(fractions)
    slack = (max_path_mi / 2) ** 2 - (straight_mi / 2) ** 2
    largest = math.sqrt(slack) / straight_mi if slack > 0 else 0.0
    clamped = [math.copysign(min(abs(f), largest), f) for f in fractions]
    unique = list(dict.fromkeys(round(f, 4) for f in clamped if abs(f) >= MIN_VIA_FRACTION))
    return unique


def snap_to_grid(lat: float, lon: float, step: float = 0.05) -> tuple[float, float]:
    """Snap a coordinate to the centre of a ``step``-degree weather cell."""
    return (round(round(lat / step) * step, 4), round(round(lon / step) * step, 4))


# --------------------------------------------------------------------------- mercator grid


def mercator_y(lat: float) -> float:
    lat = max(-MAX_MERCATOR_LAT, min(MAX_MERCATOR_LAT, lat))
    return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def lat_from_mercator_y(y: float) -> float:
    return math.degrees(2 * math.atan(math.exp(y)) - math.pi / 2)


@dataclass(frozen=True)
class Grid:
    """Raster grid over a bbox. Rows are evenly spaced in Web-Mercator Y, row 0 = north.

    Cell ``(col, row)`` is the pixel whose *centre* is returned by :meth:`center`.
    """

    west: float
    south: float
    east: float
    north: float
    cols: int
    rows: int
    cells: tuple[tuple[int, int], ...]  # only the in-corridor cells

    def center(self, col: int, row: int) -> Point:
        lon = self.west + (col + 0.5) * (self.east - self.west) / self.cols
        y_north, y_south = mercator_y(self.north), mercator_y(self.south)
        lat = lat_from_mercator_y(y_north - (row + 0.5) * (y_north - y_south) / self.rows)
        return (lon, lat)

    def centers(self) -> list[Point]:
        return [self.center(col, row) for col, row in self.cells]


def build_corridor_grid(
    routes: list[list[Point]],
    buffer_mi: float = 35.0,
    max_cells: int = 180,
    min_spacing_deg: float = 0.1,
) -> Grid:
    """Grid over the union of ``buffer_mi`` buffers around ``routes``.

    The spacing grows (never below ``min_spacing_deg`` in latitude and longitude)
    until at most ``max_cells`` cell centres fall inside the corridor.
    """
    samples: list[Point] = []
    for route in routes:
        samples.extend(sample_along(route, cumulative_miles(route), 10.0))
    index = PointIndex(samples, buffer_mi)

    max_lat = min(MAX_MERCATOR_LAT, max(abs(p[1]) for p in samples))
    pad_lat = buffer_mi / MI_PER_DEG_LAT
    pad_lon = buffer_mi / (MI_PER_DEG_LAT * math.cos(math.radians(min(MAX_MERCATOR_LAT, max_lat + pad_lat))))
    west = min(p[0] for p in samples) - pad_lon
    east = max(p[0] for p in samples) + pad_lon
    south = max(-MAX_MERCATOR_LAT, min(p[1] for p in samples) - pad_lat)
    north = min(MAX_MERCATOR_LAT, max(p[1] for p in samples) + pad_lat)
    y_north, y_south = mercator_y(north), mercator_y(south)

    # Lon step in degrees == Mercator-Y step in radians keeps cells square on the map.
    floor_step = min_spacing_deg / math.cos(math.radians(min(MAX_MERCATOR_LAT, max_lat + pad_lat)))
    step = floor_step
    while True:
        cols = max(1, math.ceil((east - west) / step))
        rows = max(1, math.ceil((y_north - y_south) / math.radians(step)))
        grid_east = west + cols * step
        grid_south = lat_from_mercator_y(y_north - rows * math.radians(step))
        shell = Grid(west, grid_south, grid_east, north, cols, rows, ())
        cells = tuple(
            (col, row)
            for row in range(rows)
            for col in range(cols)
            if index.any_within(shell.center(col, row))
        )
        if len(cells) <= max_cells:
            return Grid(west, grid_south, grid_east, north, cols, rows, cells)
        step *= max(1.05, math.sqrt(len(cells) / max_cells))
