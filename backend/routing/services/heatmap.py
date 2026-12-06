"""48-hour corridor heatmap: a Mercator-even grid of hourly weather and risk, in columnar form."""
from __future__ import annotations

import logging
import time
from datetime import datetime

from .geometry import Point, build_corridor_grid, snap_to_grid
from .planner import HOUR_S, floor_hour, iso_z
from .providers.open_meteo import OpenMeteoClient
from .risk import worst_level

logger = logging.getLogger(__name__)

HOURS = 49  # hour 0 (the current UTC hour) through hour 48
CORRIDOR_BUFFER_MI = 35.0
MAX_CELLS = 180


def build_heatmap(routes: list[list[Point]], load_lb: float, weather: OpenMeteoClient, now: datetime) -> dict:
    started = time.perf_counter()
    grid = build_corridor_grid(routes, buffer_mi=CORRIDOR_BUFFER_MI, max_cells=MAX_CELLS)
    start_ts = floor_hour(now.timestamp())
    end_ts = start_ts + (HOURS - 1) * HOUR_S

    snapped = [snap_to_grid(lat, lon) for lon, lat in grid.centers()]
    series = weather.fetch(set(snapped), start_ts, end_ts)
    grid_done = time.perf_counter()

    wind: list[list[float]] = []
    gust: list[list[float]] = []
    rain: list[list[float]] = []
    snow: list[list[float]] = []
    risk: list[list[int]] = []
    for cell in snapped:
        hourly = [series[cell].at(start_ts + h * HOUR_S) for h in range(HOURS)]
        wind.append([w.wind_mph for w in hourly])
        gust.append([w.gust_mph for w in hourly])
        rain.append([w.rain_in_hr for w in hourly])
        snow.append([w.snow_in_hr for w in hourly])
        risk.append([int(worst_level(w, load_lb)) for w in hourly])

    logger.info(
        "heatmap done in %.2fs (grid+weather %.2fs): %d cells on a %dx%d grid",
        time.perf_counter() - started, grid_done - started, len(grid.cells), grid.cols, grid.rows,
    )
    return {
        "start_time": iso_z(start_ts),
        "hours": HOURS,
        "grid": {
            "west": round(grid.west, 6),
            "south": round(grid.south, 6),
            "east": round(grid.east, 6),
            "north": round(grid.north, 6),
            "cols": grid.cols,
            "rows": grid.rows,
        },
        "cells": [list(cell) for cell in grid.cells],
        "wind": wind,
        "gust": gust,
        "rain": rain,
        "snow": snow,
        "risk": risk,
    }
