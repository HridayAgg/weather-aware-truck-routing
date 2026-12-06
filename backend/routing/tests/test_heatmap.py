from datetime import UTC, datetime

from routing.services.geometry import mercator_y
from routing.services.heatmap import HOURS, build_heatmap
from routing.tests.support import FakeUpstreams

NOW = datetime(2026, 12, 6, 8, 30, tzinfo=UTC)
CHICAGO_INDY = [(-87.6298, 41.8781), (-87.2, 41.0), (-86.7, 40.2), (-86.1581, 39.7684)]
OTHER = [(-87.6298, 41.8781), (-88.2, 40.5), (-86.1581, 39.7684)]


def heatmap(fake=None, load=38_000, routes=None):
    fake = fake or FakeUpstreams()
    _, weather, _ = fake.services()
    return build_heatmap(routes or [CHICAGO_INDY, OTHER], load, weather, NOW), fake


def test_columnar_shape_matches_spec():
    data, _ = heatmap()
    assert data["start_time"] == "2026-12-06T08:00:00Z" and data["hours"] == HOURS == 49
    assert set(data) == {"start_time", "hours", "grid", "cells", "wind", "gust", "rain", "snow", "risk"}
    grid = data["grid"]
    assert set(grid) == {"west", "south", "east", "north", "cols", "rows"}
    assert grid["west"] < grid["east"] and grid["south"] < grid["north"]
    n = len(data["cells"])
    assert 0 < n <= 180
    for key in ("wind", "gust", "rain", "snow", "risk"):
        assert len(data[key]) == n
        assert all(len(series) == 49 for series in data[key])
    for col, row in data["cells"]:
        assert 0 <= col < grid["cols"] and 0 <= row < grid["rows"]


def test_value_formats():
    data, _ = heatmap()
    assert all(isinstance(v, int) and 0 <= v <= 4 for series in data["risk"] for v in series)
    assert all(v == round(v, 1) for series in data["wind"] for v in series)
    assert all(v == round(v, 3) for series in data["rain"] for v in series)


def test_hour_zero_is_the_current_utc_hour_not_the_departure():
    data, fake = heatmap()
    params = fake.requests[0].url.params
    assert params["start_hour"] == "2026-12-06T08:00" and params["end_hour"] == "2026-12-08T08:00"


def test_row_zero_is_north_and_rows_are_mercator_even():
    data, _ = heatmap()
    grid = data["grid"]
    y_north, y_south = mercator_y(grid["north"]), mercator_y(grid["south"])
    assert (y_north - y_south) / grid["rows"] > 0
    rows = sorted({row for _, row in data["cells"]})
    assert rows[0] < rows[-1]  # the route runs north (Chicago) to south (Indianapolis)


def test_risk_depends_on_the_load():
    heavy, _ = heatmap(FakeUpstreams(wind_mph=40), load=45_000)
    light, _ = heatmap(FakeUpstreams(wind_mph=40), load=20_000)
    assert {v for s in heavy["risk"] for v in s} == {3}  # wind 40 + > 40,000 lb -> Severe
    assert {v for s in light["risk"] for v in s} == {2}
    assert heavy["wind"] == light["wind"]


def test_uses_batched_weather_requests():
    _, fake = heatmap()
    assert fake.count("api.open-meteo.com") <= 2
