"""Provider clients against recorded fixtures and a mock transport (no network)."""
import json

import httpx
import pytest

from routing.services.errors import ForecastUnavailable, NoRouteError, UpstreamError, UpstreamTimeout
from routing.services.geometry import cumulative_miles
from routing.services.profile import Profile
from routing.services.providers import http as http_module
from routing.services.providers.open_meteo import OpenMeteoClient
from routing.services.providers.osrm import OsrmClient, parse_route
from routing.services.providers.photon import PhotonClient
from routing.services.providers.valhalla import ValhallaClient, parse_trip
from routing.tests.support import FIXTURE_WEATHER_START, FakeUpstreams, encode_polyline, load_fixture

START = FIXTURE_WEATHER_START
END = START + 24 * 3600


def client_for(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


# ------------------------------------------------------------------ valhalla


def test_parse_recorded_valhalla_trip():
    data = load_fixture("valhalla_primary.json")
    route = parse_trip(data["trip"], "valhalla")
    assert route.source == "valhalla"
    assert route.distance_mi == pytest.approx(data["trip"]["summary"]["length"])
    assert cumulative_miles(route.points)[-1] == pytest.approx(route.distance_mi, rel=0.02)
    profile = Profile.from_segments(cumulative_miles(route.points), route.segments)
    assert profile.total_s == pytest.approx(data["trip"]["summary"]["time"], rel=1e-3)
    assert route.roads and all(miles > 0 for _, miles in route.roads)


def test_valhalla_legs_are_stitched_without_duplicating_the_via_vertex():
    leg1 = [(0.0, 0.0), (0.1, 0.0), (0.2, 0.0)]
    leg2 = [(0.2, 0.0), (0.3, 0.0)]
    trip = {
        "summary": {"length": 20.0},
        "legs": [
            {"shape": encode_polyline(leg1), "maneuvers": [{"begin_shape_index": 0, "end_shape_index": 2, "time": 100.0, "length": 14.0, "street_names": ["I 80"]}]},
            {"shape": encode_polyline(leg2), "maneuvers": [{"begin_shape_index": 0, "end_shape_index": 1, "time": 50.0, "length": 6.9, "street_names": ["I 76"]}]},
        ],
    }
    route = parse_trip(trip, "valhalla-via")
    assert len(route.points) == 4
    assert [(s.begin_index, s.end_index, s.seconds) for s in route.segments] == [(0, 2, 100.0), (2, 3, 50.0)]
    assert dict(route.roads) == {"I 80": 14.0, "I 76": 6.9}


def test_valhalla_request_body_is_truck_costing_with_through_via():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=load_fixture("valhalla_via.json"))

    routes = ValhallaClient(client_for(handler)).route([(-87.6, 41.9), (-87.0, 40.5), (-86.2, 39.8)], 38_000, alternates=0, source="valhalla-via")
    body = seen[0]
    assert body["costing"] == "truck" and body["units"] == "miles" and body["alternates"] == 0
    assert body["costing_options"]["truck"]["weight"] == pytest.approx(33.11, abs=0.01)
    assert [loc.get("type") for loc in body["locations"]] == [None, "through", None]
    assert len(routes) == 1


def test_valhalla_weight_is_gross_vehicle_weight_for_the_load():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=load_fixture("valhalla_via.json"))

    ValhallaClient(client_for(handler)).route([(-87.6, 41.9), (-86.2, 39.8)], 38_000, alternates=0, source="valhalla")
    assert seen[0]["costing_options"]["truck"]["weight"] == pytest.approx((38_000 + 35_000) * 0.000453592, abs=0.01)


def test_valhalla_empty_load_sends_tare_only():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=load_fixture("valhalla_via.json"))

    ValhallaClient(client_for(handler)).route([(0, 0), (1, 1)], 0, alternates=0, source="valhalla")
    assert seen[0]["costing_options"]["truck"]["weight"] == pytest.approx(35_000 * 0.000453592, abs=0.01)


def test_valhalla_returns_primary_plus_alternates():
    fake = FakeUpstreams()
    finder, _, http = fake.services()
    routes = ValhallaClient(http).route([(-87.63, 41.88), (-86.16, 39.77)], 38_000, alternates=2, source="valhalla")
    assert len(routes) == 3


def test_valhalla_400_means_no_route():
    handler = lambda r: httpx.Response(400, json={"error": "No path could be found", "error_code": 442})  # noqa: E731
    with pytest.raises(NoRouteError):
        ValhallaClient(client_for(handler)).route([(0, 0), (1, 1)], 1000, alternates=0, source="valhalla")


def test_valhalla_empty_answer_is_an_upstream_error():
    with pytest.raises(UpstreamError):
        ValhallaClient(client_for(lambda r: httpx.Response(200, json={}))).route([(0, 0), (1, 1)], 1000, alternates=0, source="valhalla")


# ------------------------------------------------------------------ osrm


def test_osrm_route_parsing_uses_annotations_for_timing():
    points = [(0.0, 0.0), (0.1, 0.0), (0.2, 0.0)]
    route = {
        "geometry": encode_polyline(points),
        "distance": 32187.0,
        "duration": 900.0,
        "legs": [{"annotation": {"duration": [300.0, 600.0]}, "steps": [{"ref": "I 94;US 12", "name": "Skyway", "distance": 32187.0}]}],
    }
    parsed = parse_route(route)
    assert parsed.source == "osrm"
    assert parsed.distance_mi == pytest.approx(20.0, abs=0.01)
    assert [(s.begin_index, s.end_index, s.seconds) for s in parsed.segments] == [(0, 1, 300.0), (1, 2, 600.0)]
    assert parsed.roads[0][0] == "I 94"


def test_osrm_mismatched_annotations_fall_back_to_total_duration():
    route = {"geometry": encode_polyline([(0.0, 0.0), (0.1, 0.0), (0.2, 0.0)]), "distance": 1609.344, "duration": 900.0, "legs": [{"annotation": {"duration": [1.0]}}]}
    segments = parse_route(route).segments
    assert [(s.begin_index, s.end_index, s.seconds) for s in segments] == [(0, 2, 900.0)]


def test_osrm_client_handles_no_route_and_errors():
    def respond(payload, status=200):
        return OsrmClient(client_for(lambda r: httpx.Response(status, json=payload)))

    with pytest.raises(NoRouteError):
        respond({"code": "NoRoute"}).route([(0, 0), (1, 1)], alternatives=True)
    with pytest.raises(UpstreamError):
        respond({"code": "InvalidQuery"}).route([(0, 0), (1, 1)], alternatives=True)


# ------------------------------------------------------------------ http retries


def test_retries_503_then_succeeds_and_sleeps_with_backoff(monkeypatch):
    sleeps, attempts = [], []
    monkeypatch.setattr(http_module, "sleep", sleeps.append)

    def handler(request):
        attempts.append(1)
        return httpx.Response(503) if len(attempts) < 3 else httpx.Response(200, json={"ok": 1})

    assert http_module.request_json(client_for(handler), "GET", "https://x.test", service="X", timeout=1) == {"ok": 1}
    assert len(attempts) == 3 and sleeps == [0.5, 1.0]


def test_gives_up_after_two_retries_on_429():
    attempts = []
    handler = lambda r: (attempts.append(1), httpx.Response(429))[1]  # noqa: E731
    with pytest.raises(UpstreamError, match="HTTP 429"):
        http_module.request_json(client_for(handler), "GET", "https://x.test", service="X", timeout=1)
    assert len(attempts) == 3


def test_timeout_maps_to_upstream_timeout():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(UpstreamTimeout):
        http_module.request_json(client_for(handler), "GET", "https://x.test", service="X", timeout=1)


def test_connection_error_maps_to_upstream_error():
    def handler(request):
        raise httpx.ConnectError("nope", request=request)

    with pytest.raises(UpstreamError, match="unreachable"):
        http_module.request_json(client_for(handler), "GET", "https://x.test", service="X", timeout=1)


def test_4xx_is_not_retried():
    attempts = []
    handler = lambda r: (attempts.append(1), httpx.Response(400, json={"reason": "bad thing"}))[1]  # noqa: E731
    with pytest.raises(http_module.HttpStatusError, match="bad thing"):
        http_module.request_json(client_for(handler), "GET", "https://x.test", service="X", timeout=1)
    assert len(attempts) == 1


def test_unparseable_body_is_an_upstream_error():
    with pytest.raises(UpstreamError, match="unreadable"):
        http_module.request_json(client_for(lambda r: httpx.Response(200, text="<html>")), "GET", "https://x.test", service="X", timeout=1)


# ------------------------------------------------------------------ open-meteo


def cells(n):
    return [(30.0 + i * 0.05, -90.0) for i in range(n)]


def test_open_meteo_single_location_returns_a_dict_and_is_handled():
    fake = FakeUpstreams()
    _, weather, _ = fake.services()
    result = weather.fetch(cells(1), START, END)
    assert len(result) == 1
    series = next(iter(result.values()))
    assert series.times[0] == START and len(series.times) == 25  # END is 24 h after START


def test_open_meteo_multi_location_list_and_request_parameters():
    fake = FakeUpstreams()
    _, weather, _ = fake.services()
    result = weather.fetch(cells(5), START, END)
    assert set(result) == set(cells(5))
    params = fake.requests[0].url.params
    assert params["latitude"].count(",") == 4
    assert params["wind_speed_unit"] == "mph" and params["precipitation_unit"] == "inch"
    assert params["timeformat"] == "unixtime" and params["timezone"] == "GMT"
    assert params["start_hour"] == "2026-12-06T08:00" and params["end_hour"] == "2026-12-07T08:00"
    assert "snowfall" in params["hourly"] and "wind_gusts_10m" in params["hourly"]


def test_open_meteo_chunks_large_requests_and_caches_per_cell():
    fake = FakeUpstreams()
    _, weather, _ = fake.services()
    weather.fetch(cells(150), START, END)
    assert fake.count("api.open-meteo.com") == 2  # 150 cells -> two even chunks of 75
    sizes = sorted(len(r.url.params["latitude"].split(",")) for r in fake.requests)
    assert sizes == [75, 75]
    weather.fetch(cells(150), START, END)
    assert fake.count("api.open-meteo.com") == 2  # all cached
    weather.fetch(cells(151), START, END)  # only the one new cell is fetched
    assert fake.count("api.open-meteo.com") == 3
    assert len(fake.requests[-1].url.params["latitude"].split(",")) == 1


def test_open_meteo_cache_is_keyed_by_window():
    fake = FakeUpstreams()
    _, weather, _ = fake.services()
    weather.fetch(cells(2), START, END)
    weather.fetch(cells(2), START, END + 3600)
    assert fake.count("api.open-meteo.com") == 2


def test_open_meteo_deduplicates_cells():
    fake = FakeUpstreams()
    _, weather, _ = fake.services()
    weather.fetch(cells(3) + cells(3), START, END)
    assert len(fake.requests[0].url.params["latitude"].split(",")) == 3


def test_open_meteo_wrong_location_count_is_an_error():
    weather = OpenMeteoClient(client_for(lambda r: httpx.Response(200, json=[load_fixture("open_meteo_cell.json")])))
    with pytest.raises(UpstreamError, match="unexpected number"):
        weather.fetch(cells(3), START, END)


def test_open_meteo_incomplete_payload_is_an_error():
    weather = OpenMeteoClient(client_for(lambda r: httpx.Response(200, json={"hourly": {"time": [1]}})))
    with pytest.raises(UpstreamError, match="incomplete"):
        weather.fetch(cells(1), START, END)


def test_open_meteo_out_of_range_reason_is_forecast_unavailable():
    handler = lambda r: httpx.Response(400, json={"error": True, "reason": "end_hour is out of allowed range"})  # noqa: E731
    with pytest.raises(ForecastUnavailable):
        OpenMeteoClient(client_for(handler)).fetch(cells(1), START, END)


def test_open_meteo_server_error_surfaces_after_retries():
    fake = FakeUpstreams(weather_status=500)
    _, weather, _ = fake.services()
    with pytest.raises(UpstreamError):
        weather.fetch(cells(2), START, END)
    assert fake.count("api.open-meteo.com") == 3


# ------------------------------------------------------------------ photon


PHOTON = {
    "features": [
        {"geometry": {"coordinates": [-87.62, 41.87]}, "properties": {"name": "Chicago", "state": "Illinois", "country": "United States"}},
        {"geometry": {"coordinates": [-104.99, 39.74]}, "properties": {"name": "Denver", "city": "Denver", "state": "Colorado", "country": "United States"}},
        {"geometry": {}, "properties": {"name": "Broken"}},
        {"geometry": {"coordinates": [1, 2]}, "properties": {}},
    ]
}


def test_photon_search_builds_labels_skips_junk_and_caches():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=PHOTON)

    photon = PhotonClient(client_for(handler))
    results = photon.search("Chicago")
    assert results == [
        {"label": "Chicago, Illinois, United States", "lat": 41.87, "lon": -87.62},
        {"label": "Denver, Colorado, United States", "lat": 39.74, "lon": -104.99},
    ]
    assert photon.search("chicago") == results and len(calls) == 1


def test_photon_reverse_falls_back_to_coordinates():
    photon = PhotonClient(client_for(lambda r: httpx.Response(200, json={"features": []})))
    assert photon.reverse(10.5, 20.25) == "10.5000, 20.2500"
    photon = PhotonClient(client_for(lambda r: httpx.Response(200, json=PHOTON)))
    assert photon.reverse(41.87, -87.62) == "Chicago, Illinois, United States"


def test_shared_client_identifies_itself_to_upstreams():
    client = http_module.build_client()
    assert client.headers["user-agent"] == "HaulSafe/1.0 (assessment demo)"
    client.close()
