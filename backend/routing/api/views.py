"""Thin HTTP layer: validate, call a service, return JSON. JSON only, CSRF-exempt, no auth."""
from __future__ import annotations

from django.conf import settings
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_safe
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from ..services import heatmap, planner, providers
from ..services.errors import ValidationFailure
from ..services.routes import default_finder
from .serializers import HeatmapRequestSerializer, PlanRequestSerializer


class ApiView(APIView):
    """Base for all endpoints: stateless, JSON in/out, so no session auth and no CSRF."""

    authentication_classes: list = []
    permission_classes: list = []
    parser_classes = [JSONParser]
    throttle_classes = [ScopedRateThrottle]


class HealthView(ApiView):
    throttle_classes: list = []

    def get(self, request: Request) -> Response:
        return Response({"ok": True})


class GeocodeView(ApiView):
    throttle_scope = "geocode"

    def get(self, request: Request) -> Response:
        query = request.query_params.get("q", "").strip()
        if len(query) < 2:
            return Response({"results": []})
        return Response({"results": providers.geocoder().search(query)})


class ReverseView(ApiView):
    throttle_scope = "geocode"

    def get(self, request: Request) -> Response:
        try:
            lat, lon = float(request.query_params["lat"]), float(request.query_params["lon"])
        except (KeyError, ValueError) as exc:
            raise ValidationFailure("lat and lon query parameters are required numbers.", field="lat") from exc
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValidationFailure("lat or lon is out of range.", field="lat")
        return Response({"label": providers.geocoder().reverse(lat, lon)})


class PlanView(ApiView):
    throttle_scope = "heavy"

    def post(self, request: Request) -> Response:
        now = timezone.now()
        serializer = PlanRequestSerializer(data=request.data, context={"now": now})
        serializer.is_valid(raise_exception=True)
        result = planner.plan_trip(serializer.to_request(), default_finder(), providers.weather_client(), now)
        return Response(result)


class HeatmapView(ApiView):
    throttle_scope = "heavy"

    def post(self, request: Request) -> Response:
        serializer = HeatmapRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        routes = [[(lon, lat) for lon, lat in route] for route in data["routes"]]
        return Response(heatmap.build_heatmap(routes, data["load_lb"], providers.weather_client(), timezone.now()))


def not_found(request: HttpRequest) -> JsonResponse:
    return JsonResponse({"error": "Unknown API endpoint."}, status=404)


@require_safe
def spa_index(request: HttpRequest) -> HttpResponse:
    """Serve the built single-page app for every non-API path (client-side routing)."""
    index = settings.FRONTEND_DIST / "index.html"
    if not index.is_file():
        return JsonResponse({"error": "Not found."}, status=404)
    return HttpResponse(index.read_bytes(), content_type="text/html; charset=utf-8")
