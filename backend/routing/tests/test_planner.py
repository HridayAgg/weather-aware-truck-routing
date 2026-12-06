"""End-to-end planner runs against recorded upstream fixtures (providers mocked at the HTTP layer)."""
from datetime import UTC, datetime

import pytest

from routing.services.errors import ForecastUnavailable
from routing.services.planner import Place, PlanRequest, plan_trip
from routing.tests.support import FakeUpstreams

NOW = datetime(2026, 12, 6, 8, 30, tzinfo=UTC)
DEPARTURE = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)
LEVELS = {"LOW", "MODERATE", "HIGH", "SEVERE", "NO_TRAVEL"}


def request(**overrides) -> PlanRequest:
    values = dict(
        origin=Place(41.8781, -87.6298, "Chicago, IL"),
        destination=Place(39.7684, -86.1581, "Indianapolis, IN"),
        departure=DEPARTURE,
        load_lb=38_000,
        interval_miles=25,
        hos=False,
    )
    values.update(overrides)
    return PlanRequest(**values)


def run(fake=None, **overrides):
    fake = fake or FakeUpstreams()
    finder, weather, _ = fake.services()
    return plan_trip(request(**overrides), finder, weather, NOW), fake


@pytest.fixture
def plan():
    return run()[0]


def test_top_level_shape(plan):
    assert set(plan) == {
        "request", "generated_at", "routes", "recommended_route_id", "reasons", "advisory", "departure_advisor", "warnings",
    }
    assert plan["request"] == {
        "origin": {"lat": 41.8781, "lon": -87.6298, "label": "Chicago, IL"},
        "destination": {"lat": 39.7684, "lon": -86.1581, "label": "Indianapolis, IN"},
        "departure": "2026-12-06T09:00:00Z",
        "load_lb": 38000,
        "interval_miles": 25,
        "hos": False,
    }
    assert plan["generated_at"] == "2026-12-06T08:30:00Z"
    assert plan["warnings"] == []
    assert isinstance(plan["reasons"], list) and all(isinstance(r, str) for r in plan["reasons"])


def test_exactly_three_routes_with_spec_fields(plan):
    routes = plan["routes"]
    assert [r["id"] for r in routes] == ["A", "B", "C"]
    assert {r["source"] for r in routes} == {"valhalla"}
    for route in routes:
        assert set(route) == {
            "id", "name", "source", "distance_mi", "duration_s", "driving_s", "arrival", "geometry", "summary", "checkpoints", "rest_stops",
        }
        assert route["name"].startswith("via ")
        assert route["distance_mi"] > 150 and route["duration_s"] > 3600
        assert route["arrival"].endswith("Z")
        assert len(route["geometry"]) > 10 and all(len(p) == 2 for p in route["geometry"])
        assert route["rest_stops"] == []
    assert len({r["name"] for r in routes}) == 3


def test_geometry_is_simplified_but_spans_the_route(plan):
    route = plan["routes"][0]
    first, last = route["geometry"][0], route["geometry"][-1]
    assert first == pytest.approx([-87.63, 41.88], abs=0.05)
    assert last == pytest.approx([-86.16, 39.77], abs=0.05)
    assert len(route["geometry"]) < 400  # the raw shape has thousands of vertices


def test_checkpoint_shape_and_ordering(plan):
    for route in plan["routes"]:
        cps = route["checkpoints"]
        assert [c["index"] for c in cps] == list(range(len(cps)))
        assert cps[0]["mile"] == 0 and cps[0]["elapsed_s"] == 0
        assert cps[-1]["mile"] == pytest.approx(route["distance_mi"], abs=0.1)
        assert [c["mile"] for c in cps] == sorted(c["mile"] for c in cps)
        assert [c["eta"] for c in cps] == sorted(c["eta"] for c in cps)
        assert cps[0]["eta"] == "2026-12-06T09:00:00Z"
        assert cps[-1]["eta"] == route["arrival"]
        assert cps[-1]["elapsed_s"] == route["duration_s"]
        for cp in cps:
            assert set(cp) == {
                "index", "mile", "lat", "lon", "eta", "elapsed_s", "weather", "level", "factors", "explanation", "load_rule_applied", "owned_miles",
            }
            assert set(cp["weather"]) == {"wind_mph", "gust_mph", "rain_in_hr", "snow_in_hr", "temp_f", "weather_code"}
            assert cp["level"] in LEVELS and set(cp["factors"]) == {"wind", "rain", "snow"}
            assert set(cp["factors"].values()) <= LEVELS
            assert cp["explanation"] and cp["explanation"][0].startswith("Wind ")
        assert sum(c["owned_miles"] for c in cps) == pytest.approx(route["distance_mi"], abs=0.5)
        # 25 mile interval: origin, every 25 miles, destination
        assert len(cps) in (int(route["distance_mi"] // 25) + 2, int(route["distance_mi"] // 25) + 1)


def test_summary_is_consistent_with_checkpoints(plan):
    ranks = []
    for route in plan["routes"]:
        summary = route["summary"]
        assert set(summary["miles_by_level"]) == LEVELS
        assert sum(summary["miles_by_level"].values()) == pytest.approx(route["distance_mi"], abs=0.5)
        levels = [c["level"] for c in route["checkpoints"]]
        order = ["LOW", "MODERATE", "HIGH", "SEVERE", "NO_TRAVEL"]
        assert summary["max_level"] == max(levels, key=order.index)
        assert levels[summary["worst_checkpoint_index"]] == summary["max_level"]
        assert len(summary["sort_key"]) == 5 and summary["sort_key"][4] == route["duration_s"]
        assert 0 <= summary["avg_risk"] <= 4
        ranks.append(summary["rank"])
    assert sorted(ranks) == [1, 2, 3]


def test_recommended_route_is_rank_one_and_explained(plan):
    best = next(r for r in plan["routes"] if r["summary"]["rank"] == 1)
    assert plan["recommended_route_id"] == best["id"]
    keys = {r["id"]: tuple(r["summary"]["sort_key"]) for r in plan["routes"]}
    assert keys[best["id"]] == min(keys.values())
    assert f"Route {best['id']}" in plan["reasons"][0]
    assert plan["advisory"]["level"] in {"clear", "caution", "no_travel"}
    assert plan["advisory"]["message"]


def test_departure_advisor_covers_every_two_hours(plan):
    advisor = plan["departure_advisor"]
    offsets = [o["offset_h"] for o in advisor["options"]]
    assert offsets == list(range(0, 25, 2))
    assert advisor["best_departure_offset_h"] in offsets
    first = advisor["options"][0]
    assert first["departure"] == "2026-12-06T09:00:00Z"
    assert set(first) == {"offset_h", "departure", "best_route_id", "severe_miles", "high_miles", "no_travel_miles", "avg_risk", "duration_s"}
    # offset 0 must agree with the main recommendation
    assert first["best_route_id"] == plan["recommended_route_id"]
    best = min(advisor["options"], key=lambda o: (o["no_travel_miles"], o["severe_miles"], o["high_miles"], o["avg_risk"], o["duration_s"]))
    assert advisor["best_departure_offset_h"] == best["offset_h"]


def test_weather_is_deduplicated_and_fetched_in_few_requests():
    plan, fake = run()
    assert fake.count("api.open-meteo.com") == 1  # all unique cells of all routes in one batched call
    cells = len(fake.requests[-1].url.params["latitude"].split(","))
    total_checkpoints = sum(len(r["checkpoints"]) for r in plan["routes"])
    assert cells <= total_checkpoints


def test_second_identical_plan_hits_caches():
    fake = FakeUpstreams()
    finder, weather, _ = fake.services()
    first = plan_trip(request(), finder, weather, NOW)
    calls = len(fake.requests)
    second = plan_trip(request(), finder, weather, NOW)
    assert len(fake.requests) == calls
    assert second == first


def test_via_top_up_when_valhalla_returns_a_single_route():
    plan, fake = run(FakeUpstreams(alternates=0))
    assert [r["source"] for r in plan["routes"]][0] == "valhalla"
    assert any(r["source"] == "valhalla-via" for r in plan["routes"])
    assert len(plan["routes"]) >= 2
    assert fake.count("valhalla1.openstreetmap.de") >= 2


def test_strong_wind_and_heavy_load_trigger_no_travel_and_explanation():
    fake = FakeUpstreams(wind_mph=50)
    plan, _ = run(fake, load_lb=34_000)
    levels = {c["level"] for r in plan["routes"] for c in r["checkpoints"]}
    assert "NO_TRAVEL" in levels
    rule_cps = [c for r in plan["routes"] for c in r["checkpoints"] if c["load_rule_applied"]]
    assert rule_cps and "34,000 lb load → No Travel" in rule_cps[0]["load_rule_applied"]
    assert plan["advisory"]["level"] == "no_travel"
    assert plan["routes"][0]["checkpoints"][0]["explanation"][-1] == "Wind 50 mph + 34,000 lb load \u2192 No Travel"


def test_light_load_avoids_the_heavy_load_rule():
    fake = FakeUpstreams(wind_mph=50)
    heavy, _ = run(fake, load_lb=34_000)
    light, _ = run(FakeUpstreams(wind_mph=50), load_lb=20_000)

    def no_travel_miles(plan):
        return sum(r["summary"]["miles_by_level"]["NO_TRAVEL"] for r in plan["routes"])

    assert no_travel_miles(heavy) > no_travel_miles(light)
    assert all(c["load_rule_applied"] is None and c["level"] == "SEVERE" for r in light["routes"] for c in r["checkpoints"])
    assert light["advisory"]["level"] == "caution"


def test_hos_inserts_rest_and_shifts_later_etas():
    fake = FakeUpstreams(time_scale=5.0)  # a ~3 h drive becomes ~16 h of driving
    plan, _ = run(fake, hos=True)
    route = plan["routes"][0]
    assert route["duration_s"] > route["driving_s"]
    kinds = [s["kind"] for s in route["rest_stops"]]
    assert kinds[0] == "break" and "reset" in kinds
    stop = route["rest_stops"][0]
    assert set(stop) == {"kind", "mile", "lat", "lon", "start", "end", "duration_s"}
    assert stop["duration_s"] == 1800
    # a checkpoint after the break is shifted relative to a no-HOS plan
    plain, _ = run(FakeUpstreams(time_scale=5.0), hos=False)
    assert route["checkpoints"][-1]["elapsed_s"] > plain["routes"][0]["checkpoints"][-1]["elapsed_s"] + 1800
    assert route["checkpoints"][-1]["eta"] == route["arrival"]


def test_departure_too_far_ahead_for_the_forecast():
    far = datetime(2026, 12, 25, 9, tzinfo=UTC)  # 19 days out
    with pytest.raises(ForecastUnavailable, match="Forecast unavailable that far ahead"):
        run(departure=far)


def test_advisor_is_trimmed_near_the_forecast_horizon():
    late = datetime(2026, 12, 21, 0, tzinfo=UTC)  # ~14.6 days out, inside the 15 day horizon
    plan, _ = run(departure=late)
    assert len(plan["departure_advisor"]["options"]) < 13
    assert any("forecast horizon" in w for w in plan["warnings"])


def test_interval_changes_checkpoint_density():
    ten, _ = run(interval_miles=10)
    fifty, _ = run(interval_miles=50)
    assert len(ten["routes"][0]["checkpoints"]) > 3 * len(fifty["routes"][0]["checkpoints"])
