"""Plan orchestration: routes -> checkpoints -> weather -> risk -> recommendation."""
from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass
from datetime import UTC, datetime

from .checkpoints import Checkpoint, build_checkpoints
from .errors import ForecastUnavailable
from .geometry import Point, cumulative_miles, point_at_mile, scale_cumulative, simplify, snap_to_grid
from .profile import Profile, Timeline
from .providers.open_meteo import Cell, OpenMeteoClient
from .providers.types import ProviderRoute
from .recommend import (
    DepartureOption,
    RouteSummary,
    best_departure,
    build_advisory,
    build_reasons,
    rank_routes,
    summarize,
)
from .risk import CheckpointRisk, Level, Weather, classify
from .routes import RouteFinder, route_names
from .series import HourlySeries

logger = logging.getLogger(__name__)

HOUR_S = 3600
DEPARTURE_OFFSETS_H = tuple(range(0, 25, 2))
FORECAST_HORIZON_S = 15 * 24 * HOUR_S  # Open-Meteo serves 16 days; keep a margin
SIMPLIFY_TOLERANCE_DEG = 0.0005
ROUTE_IDS = "ABC"


@dataclass(frozen=True)
class Place:
    lat: float
    lon: float
    label: str = ""

    @property
    def point(self) -> Point:
        return (self.lon, self.lat)


@dataclass(frozen=True)
class PlanRequest:
    origin: Place
    destination: Place
    departure: datetime  # timezone-aware UTC
    load_lb: float
    interval_miles: int
    hos: bool = False


@dataclass
class PreparedRoute:
    """A route with everything that does not depend on the departure time."""

    id: str
    name: str
    source: str
    points: list[Point]
    cum: list[float]
    timeline: Timeline
    checkpoints: list[Checkpoint]
    cells: list[Cell]

    @property
    def distance_mi(self) -> float:
        return self.cum[-1]


def iso_z(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def floor_hour(ts: float) -> int:
    return int(ts // HOUR_S * HOUR_S)


def prepare_route(route: ProviderRoute, route_id: str, name: str, interval_mi: float, hos: bool) -> PreparedRoute:
    cum = scale_cumulative(cumulative_miles(route.points), route.distance_mi)
    timeline = Timeline(Profile.from_segments(cum, route.segments), hos=hos)
    checkpoints = build_checkpoints(route.points, cum, timeline, interval_mi)
    cells = [snap_to_grid(cp.lat, cp.lon) for cp in checkpoints]
    return PreparedRoute(route_id, name, route.source, route.points, cum, timeline, checkpoints, cells)


def plan_trip(request: PlanRequest, finder: RouteFinder, weather: OpenMeteoClient, now: datetime) -> dict:
    started = time.perf_counter()
    dep_ts = request.departure.timestamp()

    route_set = finder.find(request.origin.point, request.destination.point, request.load_lb)
    names = route_names([r.roads for r in route_set.routes])
    routes = [
        prepare_route(r, ROUTE_IDS[i], names[i], request.interval_miles, request.hos)
        for i, r in enumerate(route_set.routes)
    ]
    routes_done = time.perf_counter()

    horizon_ts = floor_hour(now.timestamp()) + FORECAST_HORIZON_S
    longest_s = max(r.timeline.total_s for r in routes)
    if dep_ts + longest_s > horizon_ts:
        raise ForecastUnavailable("Forecast unavailable that far ahead", field="departure")
    offsets = [h for h in DEPARTURE_OFFSETS_H if dep_ts + h * HOUR_S + longest_s <= horizon_ts]
    warnings = list(route_set.warnings)
    if len(offsets) < len(DEPARTURE_OFFSETS_H):
        warnings.append("Departure advisor is limited to departures inside the forecast horizon.")

    start_ts = floor_hour(dep_ts)
    end_ts = math.ceil((dep_ts + max(offsets) * HOUR_S + longest_s) / HOUR_S) * HOUR_S
    series = weather.fetch({cell for r in routes for cell in r.cells}, start_ts, end_ts)
    weather_done = time.perf_counter()

    # risk[route][offset] -> one CheckpointRisk per checkpoint
    forecasts: dict[int, list[list[Weather]]] = {}
    risks: dict[int, list[list[CheckpointRisk]]] = {}
    for offset in offsets:
        forecasts[offset] = [_forecast(r, series, dep_ts + offset * HOUR_S) for r in routes]
        risks[offset] = [[classify(w, request.load_lb) for w in ws] for ws in forecasts[offset]]

    summaries_by_offset = {
        offset: [_summary(r, rs) for r, rs in zip(routes, risks[offset])] for offset in offsets
    }

    summaries = summaries_by_offset[0]
    order = rank_routes(summaries)
    ranked = [(routes[i].id, summaries[i]) for i in order]
    options = [_best_option(offset, routes, s) for offset, s in summaries_by_offset.items()]
    best = best_departure(options)

    payload = {
        "request": _echo(request),
        "generated_at": iso_z(now.timestamp()),
        "routes": [
            _route_payload(r, summaries[i], order.index(i) + 1, forecasts[0][i], risks[0][i], dep_ts)
            for i, r in enumerate(routes)
        ],
        "recommended_route_id": ranked[0][0],
        "reasons": build_reasons(ranked),
        "advisory": build_advisory(*ranked[0]),
        "departure_advisor": {
            "best_departure_offset_h": best.offset_h,
            "options": [_option_payload(o, dep_ts) for o in options],
        },
        "warnings": warnings,
    }
    total = time.perf_counter() - started
    logger.info(
        "plan done in %.2fs (routes %.2fs, weather %.2fs, risk %.2fs): %d routes, %d checkpoints, %d offsets",
        total,
        routes_done - started,
        weather_done - routes_done,
        total - (weather_done - started),
        len(routes),
        sum(len(r.checkpoints) for r in routes),
        len(offsets),
    )
    return payload


# --------------------------------------------------------------------------- helpers


def _forecast(route: PreparedRoute, series: dict[Cell, HourlySeries], departure_ts: float) -> list[Weather]:
    return [series[cell].at(departure_ts + cp.elapsed_s) for cp, cell in zip(route.checkpoints, route.cells)]


def _summary(route: PreparedRoute, risks: list[CheckpointRisk]) -> RouteSummary:
    return summarize([r.level for r in risks], [cp.owned_miles for cp in route.checkpoints], route.timeline.total_s)


def _best_option(offset: int, routes: list[PreparedRoute], summaries: list[RouteSummary]) -> DepartureOption:
    top = rank_routes(summaries)[0]
    return DepartureOption(offset, routes[top].id, summaries[top])


def _echo(request: PlanRequest) -> dict:
    def place(p: Place) -> dict:
        return {"lat": p.lat, "lon": p.lon, "label": p.label}

    return {
        "origin": place(request.origin),
        "destination": place(request.destination),
        "departure": iso_z(request.departure.timestamp()),
        "load_lb": request.load_lb,
        "interval_miles": request.interval_miles,
        "hos": request.hos,
    }


def _option_payload(option: DepartureOption, dep_ts: float) -> dict:
    miles = option.summary.miles_by_level
    return {
        "offset_h": option.offset_h,
        "departure": iso_z(dep_ts + option.offset_h * HOUR_S),
        "best_route_id": option.route_id,
        "severe_miles": miles[Level.SEVERE.name],
        "high_miles": miles[Level.HIGH.name],
        "no_travel_miles": miles[Level.NO_TRAVEL.name],
        "avg_risk": option.summary.avg_risk,
        "duration_s": option.summary.duration_s,
    }


def _route_payload(
    route: PreparedRoute,
    summary: RouteSummary,
    rank: int,
    forecast: list[Weather],
    risks: list[CheckpointRisk],
    dep_ts: float,
) -> dict:
    keep = simplify(route.points, SIMPLIFY_TOLERANCE_DEG)
    return {
        "id": route.id,
        "name": route.name,
        "source": route.source,
        "distance_mi": round(route.distance_mi, 1),
        "duration_s": round(route.timeline.total_s),
        "driving_s": round(route.timeline.driving_s),
        "arrival": iso_z(dep_ts + route.timeline.total_s),
        "geometry": [[round(route.points[i][0], 5), round(route.points[i][1], 5)] for i in keep],
        "summary": {
            "miles_by_level": summary.miles_by_level,
            "avg_risk": summary.avg_risk,
            "max_level": summary.max_level.name,
            "worst_checkpoint_index": summary.worst_checkpoint_index,
            "rank": rank,
            "sort_key": list(summary.sort_key),
        },
        "checkpoints": [_checkpoint_payload(cp, w, r, dep_ts) for cp, w, r in zip(route.checkpoints, forecast, risks)],
        "rest_stops": _rest_payloads(route, dep_ts),
    }


def _checkpoint_payload(cp: Checkpoint, weather: Weather, risk: CheckpointRisk, dep_ts: float) -> dict:
    return {
        "index": cp.index,
        "mile": round(cp.mile, 1),
        "lat": round(cp.lat, 5),
        "lon": round(cp.lon, 5),
        "eta": iso_z(dep_ts + cp.elapsed_s),
        "elapsed_s": round(cp.elapsed_s),
        "weather": {
            "wind_mph": weather.wind_mph,
            "gust_mph": weather.gust_mph,
            "rain_in_hr": weather.rain_in_hr,
            "snow_in_hr": weather.snow_in_hr,
            "temp_f": weather.temp_f,
            "weather_code": weather.weather_code,
        },
        "level": risk.level.name,
        "factors": {name: level.name for name, level in risk.factors.items()},
        "explanation": risk.explanation,
        "load_rule_applied": risk.load_rule_applied,
        "owned_miles": round(cp.owned_miles, 2),
    }


def _rest_payloads(route: PreparedRoute, dep_ts: float) -> list[dict]:
    payloads = []
    for stop in route.timeline.rest_stops():
        lon, lat = point_at_mile(route.points, route.cum, stop.mile)
        payloads.append(
            {
                "kind": stop.kind,
                "mile": round(stop.mile, 1),
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "start": iso_z(dep_ts + stop.start_offset_s),
                "end": iso_z(dep_ts + stop.start_offset_s + stop.duration_s),
                "duration_s": round(stop.duration_s),
            }
        )
    return payloads
