import math

import pytest

from routing.services.geometry import (
    EARTH_RADIUS_MI,
    PointIndex,
    build_corridor_grid,
    cumulative_miles,
    decode_polyline,
    haversine_mi,
    lat_from_mercator_y,
    mercator_y,
    overlap_fraction,
    point_at_mile,
    sample_along,
    scale_cumulative,
    simplify,
    snap_to_grid,
    via_fractions,
    via_point,
)
from routing.tests.support import encode_polyline

CHICAGO = (-87.6298, 41.8781)
DENVER = (-104.9903, 39.7392)


def line(start, end, n):
    return [(start[0] + (end[0] - start[0]) * i / n, start[1] + (end[1] - start[1]) * i / n) for i in range(n + 1)]


# ------------------------------------------------------------------ polyline


def test_decode_polyline_google_reference_example():
    points = decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@", precision=5)
    assert points == pytest.approx([(-120.2, 38.5), (-120.95, 40.7), (-126.453, 43.252)])


def test_decode_polyline_round_trip_precision6():
    original = [(-87.629812, 41.878113), (-87.5, 41.9), (-90.123456, 38.654321)]
    assert decode_polyline(encode_polyline(original, 6), 6) == pytest.approx(original, abs=1e-6)


def test_decode_empty():
    assert decode_polyline("") == []


# ------------------------------------------------------------------ distances


def test_haversine_one_degree_of_longitude_at_equator():
    assert haversine_mi((0, 0), (1, 0)) == pytest.approx(EARTH_RADIUS_MI * math.pi / 180, rel=1e-9)


def test_haversine_chicago_denver():
    assert haversine_mi(CHICAGO, DENVER) == pytest.approx(918.2, abs=1.0)


def test_haversine_zero_and_symmetric():
    assert haversine_mi(CHICAGO, CHICAGO) == 0
    assert haversine_mi(CHICAGO, DENVER) == pytest.approx(haversine_mi(DENVER, CHICAGO))


def test_cumulative_miles_and_scaling():
    pts = line((0, 0), (3, 0), 3)
    cum = cumulative_miles(pts)
    assert cum[0] == 0 and len(cum) == 4
    assert cum[-1] == pytest.approx(3 * 69.093, abs=0.01)
    scaled = scale_cumulative(cum, 200.0)
    assert scaled[-1] == pytest.approx(200.0)
    assert scaled[1] / scaled[-1] == pytest.approx(1 / 3)


def test_scale_cumulative_degenerate():
    assert scale_cumulative([0.0], 5.0) == [0.0]


# ------------------------------------------------------------------ interpolation


def test_point_at_mile_interpolates_and_clamps():
    pts = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0)]
    cum = cumulative_miles(pts)
    assert point_at_mile(pts, cum, -5) == (0.0, 0.0)
    assert point_at_mile(pts, cum, cum[-1] + 5) == (1.0, 1.0)
    assert point_at_mile(pts, cum, cum[1]) == pytest.approx((1.0, 0.0))
    mid = point_at_mile(pts, cum, cum[1] / 2)
    assert mid == pytest.approx((0.5, 0.0))
    assert point_at_mile(pts, cum, cum[1] + (cum[2] - cum[1]) / 2) == pytest.approx((1.0, 0.5))


def test_point_at_mile_handles_duplicate_vertices():
    pts = [(0.0, 0.0), (0.0, 0.0), (1.0, 0.0)]
    cum = cumulative_miles(pts)
    assert point_at_mile(pts, cum, cum[-1] / 2) == pytest.approx((0.5, 0.0))


def test_sample_along_includes_both_ends():
    pts = line((0, 0), (1, 0), 10)
    cum = cumulative_miles(pts)
    samples = sample_along(pts, cum, 10.0)
    assert samples[0] == pts[0] and samples[-1] == pts[-1]
    assert len(samples) == math.ceil(cum[-1] / 10) + 1


# ------------------------------------------------------------------ simplify


def test_simplify_drops_collinear_and_keeps_corners():
    pts = [(0, 0), (1, 0.0001), (2, 0), (3, 0), (3, 5)]
    assert simplify(pts, 0.0005) == [0, 3, 4]


def test_simplify_keeps_vertex_beyond_tolerance():
    pts = [(0, 0), (1, 0.001), (2, 0)]
    assert simplify(pts, 0.0005) == [0, 1, 2]
    assert simplify(pts, 0.002) == [0, 2]


@pytest.mark.parametrize("n", [0, 1, 2])
def test_simplify_short_inputs(n):
    pts = [(0.0, 0.0), (1.0, 1.0)][:n]
    assert simplify(pts, 0.1) == list(range(n))


def test_simplify_identical_endpoints():
    pts = [(0, 0), (1, 1), (0, 0)]
    assert simplify(pts, 0.1) == [0, 1, 2]


# ------------------------------------------------------------------ proximity / overlap


def test_point_index_radius():
    index = PointIndex([(0.0, 0.0)], radius_mi=1.5)
    assert index.any_within((0.0, 0.0))
    assert index.any_within((0.0, 1.4 / 69.0))
    assert not index.any_within((0.0, 1.6 / 69.0))
    assert not index.any_within((5.0, 5.0))


def test_point_index_at_high_latitude_covers_radius_in_longitude():
    lat = 60.0
    index = PointIndex([(10.0, lat)], radius_mi=10.0)
    dlon = 9.0 / (69.17 * math.cos(math.radians(lat)))
    assert index.any_within((10.0 + dlon, lat))


def test_overlap_fraction_identical_disjoint_and_partial():
    a = line((0, 40), (2, 40), 40)
    ca = cumulative_miles(a)
    assert overlap_fraction(a, ca, a, ca) == pytest.approx(1.0)

    far = line((0, 41), (2, 41), 40)
    assert overlap_fraction(a, ca, far, cumulative_miles(far)) == 0.0

    # second half diverges by ~0.7 degrees (~48 mi)
    half = line((0, 40), (1, 40), 20) + line((1, 40.7), (2, 40.7), 20)
    ch = cumulative_miles(half)
    fraction = overlap_fraction(half, ch, a, ca)
    assert fraction == pytest.approx(53 / 154, abs=0.05)  # only the shared first leg overlaps


def test_overlap_within_tolerance_counts_as_overlap():
    a = line((0, 40), (1, 40), 20)
    near = line((0, 40 + 1.0 / 69.0), (1, 40 + 1.0 / 69.0), 20)  # 1 mile off
    assert overlap_fraction(near, cumulative_miles(near), a, cumulative_miles(a)) == pytest.approx(1.0)


# ------------------------------------------------------------------ via points


def test_via_point_is_perpendicular_at_requested_distance():
    origin, dest = (-100.0, 40.0), (-90.0, 40.0)  # due east
    straight = haversine_mi(origin, dest)
    left = via_point(origin, dest, 0.10)
    right = via_point(origin, dest, -0.10)
    assert left[0] == pytest.approx(-95.0, abs=1e-6) and right[0] == pytest.approx(-95.0, abs=1e-6)
    assert left[1] > 40.0 > right[1]  # positive fraction = left of travel = north when heading east
    offset_mi = (left[1] - 40.0) * 69.0
    assert offset_mi == pytest.approx(0.10 * straight, rel=1e-6)
    assert left[1] - 40.0 == pytest.approx(40.0 - right[1])


def test_via_point_diagonal_is_equidistant_from_both_ends():
    origin, dest = (-87.6298, 41.8781), (-104.9903, 39.7392)
    via = via_point(origin, dest, 0.15)
    assert haversine_mi(origin, via) == pytest.approx(haversine_mi(via, dest), rel=0.03)


def test_via_fractions_unrestricted():
    assert via_fractions((0.08, -0.08), 500, None) == [0.08, -0.08]


def test_via_fractions_clamped_to_router_cap():
    result = via_fractions((0.08, -0.08, 0.15, -0.15, 0.25, -0.25), straight_mi=918.2, max_path_mi=929.0)
    assert len(result) == 2 and result[0] == -result[1]
    assert 0.02 < result[0] < 0.08
    # the clamped path really fits inside the cap
    half = 918.2 / 2
    assert 2 * math.hypot(half, result[0] * 918.2) <= 929.0 + 0.1


def test_via_fractions_none_possible_when_trip_exceeds_cap():
    assert via_fractions((0.08, -0.08), 1000, 929.0) == []


def test_snap_to_grid():
    assert snap_to_grid(41.8781, -87.6298) == (41.9, -87.65)
    assert snap_to_grid(41.874, -87.626) == (41.85, -87.65)
    assert snap_to_grid(41.875, -87.625)[0] in (41.85, 41.9)


# ------------------------------------------------------------------ mercator + grid


def test_mercator_round_trip():
    for lat in (-60, -1, 0, 25.5, 41.88, 70):
        assert lat_from_mercator_y(mercator_y(lat)) == pytest.approx(lat, abs=1e-9)


def test_mercator_known_value_and_clamp():
    assert mercator_y(0) == pytest.approx(0, abs=1e-12)
    assert mercator_y(45) == pytest.approx(0.88137, abs=1e-4)
    assert mercator_y(89.9) == mercator_y(85.0)


def test_grid_rows_are_even_in_mercator_y_and_ordered_north_to_south():
    grid = build_corridor_grid([line(CHICAGO, DENVER, 100)])
    ys = [mercator_y(grid.center(0, row)[1]) for row in range(grid.rows)]
    steps = [a - b for a, b in zip(ys, ys[1:])]
    assert all(s > 0 for s in steps)  # row 0 is north
    assert max(steps) - min(steps) < 1e-9
    assert grid.center(0, 0)[1] < grid.north and grid.center(0, grid.rows - 1)[1] > grid.south
    # centres of the extreme rows are half a step inside the bbox in Mercator space
    half = steps[0] / 2
    assert mercator_y(grid.north) - ys[0] == pytest.approx(half)
    assert ys[-1] - mercator_y(grid.south) == pytest.approx(half)


def test_grid_columns_are_even_in_longitude():
    grid = build_corridor_grid([line(CHICAGO, DENVER, 100)])
    lons = [grid.center(col, 0)[0] for col in range(grid.cols)]
    steps = {round(b - a, 9) for a, b in zip(lons, lons[1:])}
    assert len(steps) == 1


def test_grid_cell_budget_and_corridor_membership():
    route = line(CHICAGO, DENVER, 200)
    grid = build_corridor_grid([route], buffer_mi=35, max_cells=180)
    assert 0 < len(grid.cells) <= 180
    assert len(set(grid.cells)) == len(grid.cells)
    samples = sample_along(route, cumulative_miles(route), 2.0)
    for col, row in grid.cells:
        assert 0 <= col < grid.cols and 0 <= row < grid.rows
        assert min(haversine_mi(grid.center(col, row), s) for s in samples) <= 35 + 1.5


def test_grid_spacing_not_below_minimum_for_short_trips():
    short = line((-87.63, 41.88), (-87.0, 41.5), 20)
    grid = build_corridor_grid([short], buffer_mi=35, max_cells=180, min_spacing_deg=0.1)
    lat_step = abs(grid.center(0, 0)[1] - grid.center(0, 1)[1])
    lon_step = grid.center(1, 0)[0] - grid.center(0, 0)[0]
    assert lat_step >= 0.1 - 1e-6 and lon_step >= 0.1 - 1e-6
    assert len(grid.cells) <= 180


def test_grid_unions_several_routes():
    a = line(CHICAGO, DENVER, 100)
    b = line(CHICAGO, (-104.99, 43.0), 100)
    one = build_corridor_grid([a], max_cells=400)
    both = build_corridor_grid([a, b], max_cells=400)
    assert both.north > one.north
