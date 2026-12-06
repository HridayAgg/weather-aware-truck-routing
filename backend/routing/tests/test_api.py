"""HTTP-level tests: validation, error shapes, response shapes, throttling and SPA serving."""
from datetime import UTC, datetime

import httpx
import pytest
from django.utils import timezone as dj_timezone
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from routing.api import views
from routing.services import providers
from routing.services.providers.photon import PhotonClient
from routing.tests.support import FakeUpstreams, plan_payload

NOW = datetime(2026, 12, 6, 8, 30, tzinfo=UTC)


@pytest.fixture
def fake(monkeypatch):
    upstreams = FakeUpstreams()
    finder, weather, http = upstreams.services()
    monkeypatch.setattr(views, "default_finder", lambda: finder)
    monkeypatch.setattr(providers, "weather_client", lambda: weather)
    monkeypatch.setattr(dj_timezone, "now", lambda: NOW)
    upstreams.http = http
    return upstreams


@pytest.fixture
def api():
    return APIClient()


def post(api, path, body):
    return api.post(path, body, format="json")


# ------------------------------------------------------------------ happy paths


def test_health(api):
    response = api.get("/api/health")
    assert response.status_code == 200 and response.json() == {"ok": True}


def test_plan_returns_the_documented_shape(api, fake):
    response = post(api, "/api/plan", plan_payload())
    assert response.status_code == 200
    body = response.json()
    assert {"request", "generated_at", "routes", "recommended_route_id", "reasons", "advisory", "departure_advisor", "warnings"} <= set(body)
    assert len(body["routes"]) == 3
    assert body["request"]["interval_miles"] == 25 and body["request"]["hos"] is False
    assert response["Content-Type"].startswith("application/json")


def test_plan_defaults_interval_and_hos(api, fake):
    payload = plan_payload()
    del payload["interval_miles"], payload["hos"]
    body = post(api, "/api/plan", payload).json()
    assert body["request"]["interval_miles"] == 25 and body["request"]["hos"] is False


def test_plan_accepts_departure_with_offset_and_normalises_to_utc(api, fake):
    body = post(api, "/api/plan", plan_payload(departure="2026-12-06T04:00:00-05:00")).json()
    assert body["request"]["departure"] == "2026-12-06T09:00:00Z"


def test_plan_hos_flag_is_echoed(api, fake):
    assert post(api, "/api/plan", plan_payload(hos=True)).json()["request"]["hos"] is True


def test_heatmap_endpoint(api, fake):
    plan = post(api, "/api/plan", plan_payload()).json()
    response = post(api, "/api/heatmap", {"routes": [r["geometry"] for r in plan["routes"]], "load_lb": 38000})
    assert response.status_code == 200
    data = response.json()
    assert data["hours"] == 49 and len(data["cells"]) == len(data["risk"]) > 0


# ------------------------------------------------------------------ validation


@pytest.mark.parametrize(
    "overrides, field, fragment",
    [
        ({"origin": {"lat": 91, "lon": -87}}, "origin.lat", "less than or equal to 90"),
        ({"origin": {"lat": 41, "lon": -181}}, "origin.lon", "greater than or equal to -180"),
        ({"destination": {"lat": -91, "lon": 0}}, "destination.lat", "greater than or equal to -90"),
        ({"origin": {"lat": 41.8781, "lon": -87.6298}, "destination": {"lat": 41.8785, "lon": -87.6299}}, "destination", "more than 1 mile"),
        ({"load_lb": 80_001}, "load_lb", "80,000 lb or less"),
        ({"load_lb": -1}, "load_lb", "zero or more"),
        ({"load_lb": "heavy"}, "load_lb", "valid number"),
        ({"interval_miles": 15}, "interval_miles", "10, 25 or 50"),
        ({"departure": "2026-12-06T06:00:00Z"}, "departure", "1 hour in the past"),
        ({"departure": "2026-12-17T00:00:00Z"}, "departure", "next 10 days"),
        ({"departure": "tomorrow-ish"}, "departure", "Datetime"),
    ],
)
def test_validation_errors_use_the_error_shape(api, fake, overrides, field, fragment):
    response = post(api, "/api/plan", plan_payload(**overrides))
    assert response.status_code == 400
    body = response.json()
    assert set(body) == {"error", "field"}
    assert body["field"] == field and fragment in body["error"]
    assert fake.requests == []  # rejected before any upstream call


def test_boundary_values_are_accepted(api, fake):
    assert post(api, "/api/plan", plan_payload(load_lb=80_000)).status_code == 200
    assert post(api, "/api/plan", plan_payload(load_lb=0)).status_code == 200
    assert post(api, "/api/plan", plan_payload(departure="2026-12-06T07:30:00Z")).status_code == 200  # exactly 1 h ago


def test_missing_fields_are_reported(api, fake):
    payload = plan_payload()
    del payload["load_lb"]
    body = post(api, "/api/plan", payload).json()
    assert body["field"] == "load_lb" and "required" in body["error"]


def test_malformed_json_is_a_400(api, fake):
    response = api.post("/api/plan", "{not json", content_type="application/json")
    assert response.status_code == 400 and response.json() == {"error": "Request body must be valid JSON."}


def test_non_json_content_type_is_rejected(api, fake):
    response = api.post("/api/plan", "a=b", content_type="application/x-www-form-urlencoded")
    assert response.status_code == 415 and "error" in response.json()


@pytest.mark.parametrize(
    "body",
    [
        {"routes": [], "load_lb": 1000},
        {"routes": [[[0, 0]]], "load_lb": 1000},
        {"routes": [[[0, 0], [1, 95]]], "load_lb": 1000},
        {"routes": [[[0, 0], [1]]], "load_lb": 1000},
        {"routes": [[[0, 0], [1, 1]]], "load_lb": 99_999},
        {"load_lb": 1000},
    ],
)
def test_heatmap_validation(api, fake, body):
    response = post(api, "/api/heatmap", body)
    assert response.status_code == 400 and "error" in response.json()


def test_heatmap_rejects_too_many_routes(api, fake):
    route = [[0, 0], [1, 1]]
    assert post(api, "/api/heatmap", {"routes": [route] * 6, "load_lb": 1}).status_code == 400


# ------------------------------------------------------------------ upstream failures


def test_weather_outage_is_a_502(api, monkeypatch):
    upstreams = FakeUpstreams(weather_status=503)
    finder, weather, _ = upstreams.services()
    monkeypatch.setattr(views, "default_finder", lambda: finder)
    monkeypatch.setattr(providers, "weather_client", lambda: weather)
    monkeypatch.setattr(dj_timezone, "now", lambda: NOW)
    response = post(api, "/api/plan", plan_payload())
    assert response.status_code == 502
    assert "Open-Meteo" in response.json()["error"]


def test_upstream_timeout_is_a_504(api, monkeypatch):
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    from routing.services.providers.open_meteo import OpenMeteoClient
    from routing.services.providers.osrm import OsrmClient
    from routing.services.providers.valhalla import ValhallaClient
    from routing.services.routes import RouteFinder

    monkeypatch.setattr(views, "default_finder", lambda: RouteFinder(ValhallaClient(http), OsrmClient(http)))
    monkeypatch.setattr(providers, "weather_client", lambda: OpenMeteoClient(http))
    monkeypatch.setattr(dj_timezone, "now", lambda: NOW)
    response = post(api, "/api/plan", plan_payload())
    assert response.status_code == 504
    assert "timed out" in response.json()["error"]


def test_unexpected_exception_is_a_json_500(api, monkeypatch, fake):
    monkeypatch.setattr(views.planner, "plan_trip", lambda *a, **k: 1 / 0)
    response = APIClient(raise_request_exception=False).post("/api/plan", plan_payload(), format="json")
    assert response.status_code == 500 and response.json() == {"error": "Internal server error."}


# ------------------------------------------------------------------ routing + misc


def test_method_not_allowed_and_unknown_api_paths_are_json(api):
    response = api.get("/api/plan")
    assert response.status_code == 405 and "error" in response.json()
    response = api.get("/api/nope")
    assert response.status_code == 404 and response.json() == {"error": "Unknown API endpoint."}


def test_no_csrf_token_needed_for_json_posts(fake):
    client = APIClient(enforce_csrf_checks=True)
    assert client.post("/api/plan", plan_payload(), format="json").status_code == 200


def test_throttle_limits_heavy_endpoints_per_ip(api, fake, monkeypatch):
    monkeypatch.setattr(ScopedRateThrottle, "THROTTLE_RATES", {"heavy": "2/min", "geocode": "100/min"})
    codes = [post(api, "/api/plan", plan_payload()).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    body = post(api, "/api/plan", plan_payload()).json()
    assert body["error"].startswith("Too many requests")


# ------------------------------------------------------------------ geocoding


@pytest.fixture
def photon(monkeypatch):
    payload = {"features": [{"geometry": {"coordinates": [-87.62, 41.87]}, "properties": {"name": "Chicago", "state": "Illinois", "country": "United States"}}]}
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload)))
    monkeypatch.setattr(providers, "geocoder", lambda: PhotonClient(http))


def test_geocode(api, photon):
    body = api.get("/api/geocode", {"q": "Chicago"}).json()
    assert body == {"results": [{"label": "Chicago, Illinois, United States", "lat": 41.87, "lon": -87.62}]}


def test_geocode_short_query_returns_nothing(api, photon):
    assert api.get("/api/geocode", {"q": "C"}).json() == {"results": []}
    assert api.get("/api/geocode").json() == {"results": []}


def test_reverse(api, photon):
    assert api.get("/api/reverse", {"lat": 41.87, "lon": -87.62}).json() == {"label": "Chicago, Illinois, United States"}


@pytest.mark.parametrize("params", [{}, {"lat": "x", "lon": "1"}, {"lat": 95, "lon": 1}, {"lat": 1, "lon": 200}])
def test_reverse_validation(api, photon, params):
    response = api.get("/api/reverse", params)
    assert response.status_code == 400 and response.json()["field"] == "lat"


# ------------------------------------------------------------------ single page app


def test_spa_fallback_serves_index_for_client_routes(api, settings, tmp_path):
    (tmp_path / "index.html").write_text("<html>spa</html>")
    settings.FRONTEND_DIST = tmp_path
    for path in ("/", "/trip/42", "/some/deep/link"):
        response = api.get(path)
        assert response.status_code == 200 and response.content == b"<html>spa</html>"
        assert response["Content-Type"].startswith("text/html")


def test_spa_fallback_without_a_build_is_a_json_404(api, settings, tmp_path):
    settings.FRONTEND_DIST = tmp_path / "missing"
    response = api.get("/trip/1")
    assert response.status_code == 404 and response.json() == {"error": "Not found."}


def test_api_paths_never_fall_into_the_spa(api, settings, tmp_path):
    (tmp_path / "index.html").write_text("<html>spa</html>")
    settings.FRONTEND_DIST = tmp_path
    assert api.get("/api/missing").json() == {"error": "Unknown API endpoint."}
