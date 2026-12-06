"""Route discovery: Valhalla (+ via-waypoint top-up) with OSRM as the fallback."""
from __future__ import annotations

import logging
import re
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import lru_cache

from django.core.cache import BaseCache, caches

from . import providers
from .errors import NoRouteError, ServiceError
from .geometry import Point, cumulative_miles, haversine_mi, overlap_fraction, via_fractions, via_point
from .providers.osrm import OsrmClient
from .providers.types import ProviderRoute
from .providers.valhalla import ValhallaClient

logger = logging.getLogger(__name__)

TARGET_ROUTES = 3
VIA_FRACTIONS = (0.08, -0.08, 0.15, -0.15, 0.25, -0.25)  # of the straight-line distance, tried in order
MAX_OVERLAP = 0.8  # a candidate overlapping an existing route more than this is a duplicate
VALHALLA_MAX_PATH_MI = 929.0  # Valhalla rejects requests longer than 1500 km (straight-line, summed over legs)
MAX_SHRINKS = 2  # retries with a smaller offset when the router says the request is too long
SHRINK_FACTOR = 0.85
VIA_CONCURRENCY = 2  # be gentle with the public routers
CACHE_TTL_S = 60 * 60
INCOMPLETE_CACHE_TTL_S = 5 * 60  # a short set may just mean the public router was throttled

_HIGHWAY_RE = re.compile(r"^(I|US|[A-Z]{2})[ -](\d+[A-Z]?)\b")


@dataclass
class RouteSet:
    routes: list[ProviderRoute]
    warnings: list[str] = field(default_factory=list)


class RouteFinder:
    def __init__(self, valhalla: ValhallaClient, osrm: OsrmClient, cache: BaseCache | None = None) -> None:
        self._valhalla = valhalla
        self._osrm = osrm
        self._cache = cache if cache is not None else caches["default"]

    def find(self, origin: Point, destination: Point, load_lb: float) -> RouteSet:
        key = f"routes:{origin[0]:.4f},{origin[1]:.4f}:{destination[0]:.4f},{destination[1]:.4f}:{round(load_lb / 1000)}"
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        warnings: list[str] = []
        try:
            routes = self._gather(
                origin,
                destination,
                primary=lambda: self._valhalla.route([origin, destination], load_lb, alternates=2, source="valhalla"),
                via=lambda v: self._valhalla.route([origin, v, destination], load_lb, alternates=0, source="valhalla-via"),
                max_via_path_mi=VALHALLA_MAX_PATH_MI,
            )
        except ServiceError as exc:
            logger.warning("Valhalla failed (%s); falling back to OSRM", exc.message)
            routes = self._gather(
                origin,
                destination,
                primary=lambda: self._osrm.route([origin, destination], alternatives=True),
                via=lambda v: self._osrm.route([origin, v, destination], alternatives=False),
            )
            warnings.append("Truck routing was unavailable; these routes come from OSRM and are not truck-restricted.")

        if len(routes) < TARGET_ROUTES:
            count = len(routes)
            noun, verb = ("route", "exists") if count == 1 else ("routes", "exist")
            warnings.append(f"Only {count} distinct truck {noun} {verb}; showing {count}.")
        result = RouteSet(routes, warnings)
        self._cache.set(key, result, CACHE_TTL_S if len(routes) >= TARGET_ROUTES else INCOMPLETE_CACHE_TTL_S)
        return result

    def _gather(
        self,
        origin: Point,
        destination: Point,
        primary: Callable[[], list[ProviderRoute]],
        via: Callable[[Point], list[ProviderRoute]],
        max_via_path_mi: float | None = None,
    ) -> list[ProviderRoute]:
        """Primary + alternates, then via-waypoint candidates, stopping at three distinct routes.

        The primary call and the first via candidate run together; later candidates run
        in pairs. A failed primary raises (so the caller can fall back); failed via
        candidates are simply skipped.
        """
        tasks: list[Callable[[], list[ProviderRoute]]] = [primary]
        fractions = via_fractions(VIA_FRACTIONS, haversine_mi(origin, destination), max_via_path_mi)
        tasks += [(lambda f=f: _via_with_shrink(origin, destination, f, via)) for f in fractions]

        selected: list[ProviderRoute] = []
        with ThreadPoolExecutor(max_workers=VIA_CONCURRENCY) as pool:
            for start in range(0, len(tasks), VIA_CONCURRENCY):
                futures = [pool.submit(task) for task in tasks[start : start + VIA_CONCURRENCY]]
                for number, future in enumerate(futures, start=start):
                    try:
                        candidates = future.result()
                    except ServiceError as exc:
                        if number == 0:
                            raise
                        logger.info("via candidate %d skipped: %s", number, exc.message)
                        continue
                    for route in candidates:
                        if len(selected) < TARGET_ROUTES and _is_distinct(route, selected):
                            selected.append(route)
                if len(selected) >= TARGET_ROUTES:
                    break
        return selected


def _via_with_shrink(
    origin: Point, destination: Point, fraction: float, via: Callable[[Point], list[ProviderRoute]]
) -> list[ProviderRoute]:
    """Route via the offset point; if the router's own distance cap bites, retry with a smaller offset."""
    for attempt in range(MAX_SHRINKS + 1):
        try:
            return via(via_point(origin, destination, fraction))
        except NoRouteError as exc:
            if attempt == MAX_SHRINKS or "max distance" not in exc.message.lower():
                raise
            fraction *= SHRINK_FACTOR
    raise AssertionError("unreachable")


def _is_distinct(candidate: ProviderRoute, selected: list[ProviderRoute]) -> bool:
    if not selected:
        return True
    cand_cum = cumulative_miles(candidate.points)
    return all(
        overlap_fraction(candidate.points, cand_cum, other.points, cumulative_miles(other.points)) < MAX_OVERLAP
        for other in selected
    )


# --------------------------------------------------------------------------- naming


def normalize_road(name: str) -> str | None:
    """"I 76 West" -> "I-76"; returns None for non-highway names."""
    match = _HIGHWAY_RE.match(name)
    return f"{match.group(1)}-{match.group(2)}" if match else None


def ranked_roads(roads: list[tuple[str, float]]) -> list[str]:
    """Highway names (normalised) ordered by miles travelled; falls back to street names."""
    highways: dict[str, float] = defaultdict(float)
    streets: dict[str, float] = defaultdict(float)
    for name, miles in roads:
        normalized = normalize_road(name)
        (highways if normalized else streets)[normalized or name] += miles
    ordered = sorted(highways, key=highways.__getitem__, reverse=True)
    if len(ordered) < 2:
        ordered += sorted(streets, key=streets.__getitem__, reverse=True)[: 2 - len(ordered)]
    return ordered


def route_names(roads_per_route: list[list[tuple[str, float]]]) -> list[str]:
    """Short "via I-80 / I-76" labels, kept unique across the route set."""
    taken: set[str] = set()
    names = []
    for roads in roads_per_route:
        ranked = ranked_roads(roads)
        options = [ranked[:2]]
        if len(ranked) >= 3:  # alternative pairings when two routes share their top roads
            options += [ranked[:1] + ranked[2:3], ranked[1:3]]
        candidates = [f"via {' / '.join(o)}" for o in options if o] or ["via local roads"]
        name = next((c for c in candidates if c not in taken), f"{candidates[0]} (alt {len(taken) + 1})")
        taken.add(name)
        names.append(name)
    return names


@lru_cache(maxsize=1)
def default_finder() -> RouteFinder:
    """The production finder wired to the shared HTTP client."""
    return RouteFinder(providers.valhalla_client(), providers.osrm_client())
