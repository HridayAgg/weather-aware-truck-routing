"""RouteFinder with scripted fake providers: top-up, de-duplication, fallback, caching, naming."""
import pytest
from django.core.cache import cache

from routing.services.errors import NoRouteError, UpstreamError
from routing.services.geometry import via_point
from routing.services.profile import Segment
from routing.services.providers.types import ProviderRoute
from routing.services.routes import (
    TARGET_ROUTES,
    RouteFinder,
    normalize_road,
    ranked_roads,
    route_names,
)

ORIGIN = (-87.63, 41.88)
DESTINATION = (-86.16, 39.77)  # Chicago -> Indianapolis, ~165 mi


def bowed(offset_deg, source="valhalla", roads=None):
    """A route from ORIGIN to DESTINATION bowed sideways by ``offset_deg`` at its middle."""
    n = 60
    points = []
    for i in range(n + 1):
        t = i / n
        bow = offset_deg * 4 * t * (1 - t)
        points.append((ORIGIN[0] + (DESTINATION[0] - ORIGIN[0]) * t + bow, ORIGIN[1] + (DESTINATION[1] - ORIGIN[1]) * t))
    return ProviderRoute(source, points, 170.0 + abs(offset_deg) * 10, [Segment(0, n, 10000.0)], roads or [("I 65", 100.0)])


class FakeValhalla:
    def __init__(self, primary, via_results=None, fail_primary=None, via_errors=None):
        self.primary_routes = primary
        self.via_results = via_results or {}
        self.fail_primary = fail_primary
        self.via_errors = via_errors or {}
        self.calls = []

    def route(self, waypoints, load_lb, *, alternates, source):
        self.calls.append((len(waypoints), source, alternates))
        if len(waypoints) == 2:
            if self.fail_primary:
                raise self.fail_primary
            return self.primary_routes
        via = waypoints[1]
        # which fraction was it? sign of the lateral offset identifies the side
        side = "left" if via[0] < (ORIGIN[0] + DESTINATION[0]) / 2 else "right"
        key = (side, round(abs(via[0] - (ORIGIN[0] + DESTINATION[0]) / 2), 1))
        if side in self.via_errors:
            error = self.via_errors[side]
            if isinstance(error, list):
                if error:
                    raise error.pop(0)
            else:
                raise error
        return self.via_results.get(side, [bowed(1.0, "valhalla-via")]) if key else []


class FakeOsrm:
    def __init__(self, primary=None, error=None):
        self.primary = primary or []
        self.error = error
        self.calls = []

    def route(self, waypoints, *, alternatives):
        self.calls.append(len(waypoints))
        if self.error:
            raise self.error
        return self.primary if len(waypoints) == 2 else [bowed(-0.9, "osrm")]


def finder(valhalla, osrm=None):
    return RouteFinder(valhalla, osrm or FakeOsrm())


def test_three_primary_routes_need_no_top_up():
    valhalla = FakeValhalla([bowed(0), bowed(0.8), bowed(-0.8)])
    result = finder(valhalla).find(ORIGIN, DESTINATION, 38000)
    assert len(result.routes) == 3 and result.warnings == []
    assert [r.source for r in result.routes] == ["valhalla"] * 3
    # primary request is paired with at most the first via candidate; later candidates never fire
    assert sum(1 for c in valhalla.calls if c[0] == 3) <= 1
    assert valhalla.calls[0] == (2, "valhalla", 2)


def test_via_top_up_reaches_three_and_stops():
    valhalla = FakeValhalla([bowed(0), bowed(0.8)], via_results={"left": [bowed(-1.0, "valhalla-via")], "right": [bowed(-1.0, "valhalla-via")]})
    result = finder(valhalla).find(ORIGIN, DESTINATION, 38000)
    assert [r.source for r in result.routes] == ["valhalla", "valhalla", "valhalla-via"]
    assert result.warnings == []
    assert sum(1 for c in valhalla.calls if c[0] == 3) <= 2  # stopped after the first batch of two


def test_duplicate_via_routes_are_rejected_and_warned_about():
    same = [bowed(0.02, "valhalla-via")]  # ~overlaps the primary
    valhalla = FakeValhalla([bowed(0)], via_results={"left": same, "right": same})
    result = finder(valhalla).find(ORIGIN, DESTINATION, 38000)
    assert len(result.routes) == 1
    assert result.warnings == ["Only 1 distinct truck route exists; showing 1."]
    assert sum(1 for c in valhalla.calls if c[0] == 3) == 6  # every candidate was tried


def test_two_distinct_routes_warning_is_pluralised():
    same = [bowed(0.02, "valhalla-via")]
    valhalla = FakeValhalla([bowed(0), bowed(1.0)], via_results={"left": same, "right": same})
    result = finder(valhalla).find(ORIGIN, DESTINATION, 38000)
    assert result.warnings == ["Only 2 distinct truck routes exist; showing 2."]


def test_failed_via_candidates_are_skipped():
    valhalla = FakeValhalla(
        [bowed(0)],
        via_results={"right": [bowed(1.0, "valhalla-via"), bowed(-1.0, "valhalla-via")]},
        via_errors={"left": NoRouteError("no path")},
    )
    result = finder(valhalla).find(ORIGIN, DESTINATION, 38000)
    assert len(result.routes) == 3


def test_distance_cap_error_retries_with_a_smaller_offset():
    errors = [NoRouteError("Path distance exceeds the max distance limit: 1500000 meters")]
    valhalla = FakeValhalla([bowed(0), bowed(1.0)], via_results={"left": [bowed(-1.0, "valhalla-via")]}, via_errors={"left": errors})
    result = finder(valhalla).find(ORIGIN, DESTINATION, 38000)
    assert len(result.routes) == 3
    assert errors == []  # the failing call was consumed, then the retry succeeded


def test_other_no_route_errors_are_not_retried():
    valhalla = FakeValhalla([bowed(0)], via_errors={"left": NoRouteError("no path"), "right": NoRouteError("no path")})
    finder(valhalla).find(ORIGIN, DESTINATION, 38000)
    assert sum(1 for c in valhalla.calls if c[0] == 3) == 6


def test_valhalla_failure_falls_back_to_osrm_with_a_warning():
    valhalla = FakeValhalla([], fail_primary=UpstreamError("down"))
    osrm = FakeOsrm(primary=[bowed(0, "osrm"), bowed(1.0, "osrm")])
    result = finder(valhalla, osrm).find(ORIGIN, DESTINATION, 38000)
    assert [r.source for r in result.routes] == ["osrm"] * 3
    assert any("OSRM" in w for w in result.warnings)


def test_no_route_anywhere_raises():
    valhalla = FakeValhalla([], fail_primary=NoRouteError("none"))
    with pytest.raises(NoRouteError):
        finder(valhalla, FakeOsrm(error=NoRouteError("none either"))).find(ORIGIN, DESTINATION, 38000)


def test_results_are_cached_per_trip_and_load_bucket():
    valhalla = FakeValhalla([bowed(0), bowed(1.0), bowed(-1.0)])
    f = finder(valhalla)
    first = f.find(ORIGIN, DESTINATION, 38000)
    calls = len(valhalla.calls)
    assert f.find(ORIGIN, DESTINATION, 38000).routes == first.routes
    assert len(valhalla.calls) == calls
    f.find(ORIGIN, DESTINATION, 20000)  # a different load is routed again
    assert len(valhalla.calls) > calls


def test_incomplete_sets_are_cached_only_briefly():
    valhalla = FakeValhalla([bowed(0)], via_errors={"left": NoRouteError("x"), "right": NoRouteError("x")})
    finder(valhalla).find(ORIGIN, DESTINATION, 1000)
    assert cache.get("routes:-87.6300,41.8800:-86.1600,39.7700:1") is not None


def test_target_is_three():
    assert TARGET_ROUTES == 3


def test_via_points_sit_on_both_sides():
    left, right = via_point(ORIGIN, DESTINATION, 0.08), via_point(ORIGIN, DESTINATION, -0.08)
    assert left != right
    assert (left[0] + right[0]) / 2 == pytest.approx((ORIGIN[0] + DESTINATION[0]) / 2, abs=1e-6)


# ------------------------------------------------------------------ naming


@pytest.mark.parametrize(
    "raw, expected",
    [("I 80", "I-80"), ("I 76 West", "I-76"), ("I 80 Expr", "I-80"), ("US 20", "US-20"), ("IL 110", "IL-110"), ("I-94", "I-94"), ("US 6 Business", "US-6"), ("Main Street", None), ("Interstate Highway", None)],
)
def test_normalize_road(raw, expected):
    assert normalize_road(raw) == expected


def test_ranked_roads_sums_variants_and_orders_by_miles():
    roads = [("I 80", 600.0), ("I 80 Expr", 53.0), ("I 76 West", 182.0), ("I 88 West", 139.0), ("Ronald Reagan Tollway", 96.0)]
    assert ranked_roads(roads) == ["I-80", "I-76", "I-88"]


def test_ranked_roads_falls_back_to_street_names():
    assert ranked_roads([("Main Street", 5.0), ("Elm Street", 9.0), ("I 5", 3.0)]) == ["I-5", "Elm Street"]
    assert ranked_roads([]) == []


def test_route_names_are_unique_and_short():
    same = [("I 80", 600.0), ("I 76", 180.0), ("US 6", 40.0)]
    names = route_names([same, same, [("US 20", 500.0), ("I 80", 300.0)]])
    assert names[0] == "via I-80 / I-76"
    assert names[1] == "via I-80 / US-6"
    assert names[2] == "via US-20 / I-80"
    assert len(set(names)) == 3


def test_route_names_without_any_roads():
    assert route_names([[]]) == ["via local roads"]


def test_route_names_exhausted_variants_get_a_suffix():
    only = [("I 80", 10.0), ("I 76", 5.0)]
    names = route_names([only, only])
    assert names[0] == "via I-80 / I-76" and names[1].startswith("via I-80 / I-76 (alt")
