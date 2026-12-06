"""Request validation. Responses are assembled by the services as plain dicts."""
from __future__ import annotations

from datetime import timedelta

from rest_framework import serializers

from ..services.geometry import haversine_mi
from ..services.planner import Place, PlanRequest

MAX_LOAD_LB = 80_000
MIN_TRIP_MI = 1.0
INTERVALS = (10, 25, 50)
MAX_ROUTES = 5
MAX_POINTS_PER_ROUTE = 20_000
PAST_TOLERANCE = timedelta(hours=1)
FUTURE_LIMIT = timedelta(days=10)


class PlaceSerializer(serializers.Serializer):
    lat = serializers.FloatField(min_value=-90, max_value=90)
    lon = serializers.FloatField(min_value=-180, max_value=180)
    label = serializers.CharField(required=False, allow_blank=True, max_length=200, default="")


class LoadField(serializers.FloatField):
    def __init__(self, **kwargs) -> None:
        super().__init__(
            min_value=0,
            max_value=MAX_LOAD_LB,
            error_messages={
                "max_value": f"Load must be {MAX_LOAD_LB:,} lb or less (the US federal gross weight limit).",
                "min_value": "Load must be zero or more.",
            },
            **kwargs,
        )


class PlanRequestSerializer(serializers.Serializer):
    """Validates ``POST /api/plan``. Pass ``context={"now": <aware datetime>}``."""

    origin = PlaceSerializer()
    destination = PlaceSerializer()
    departure = serializers.DateTimeField()
    load_lb = LoadField()
    interval_miles = serializers.ChoiceField(
        choices=INTERVALS, default=25, error_messages={"invalid_choice": "interval_miles must be 10, 25 or 50."}
    )
    hos = serializers.BooleanField(default=False)

    def validate(self, attrs: dict) -> dict:
        origin, destination = attrs["origin"], attrs["destination"]
        if haversine_mi((origin["lon"], origin["lat"]), (destination["lon"], destination["lat"])) <= MIN_TRIP_MI:
            raise serializers.ValidationError({"destination": "Origin and destination must be more than 1 mile apart."})
        now = self.context["now"]
        if attrs["departure"] < now - PAST_TOLERANCE:
            raise serializers.ValidationError({"departure": "Departure cannot be more than 1 hour in the past."})
        if attrs["departure"] > now + FUTURE_LIMIT:
            raise serializers.ValidationError({"departure": "Departure must be within the next 10 days (forecast horizon)."})
        return attrs

    def to_request(self) -> PlanRequest:
        data = self.validated_data
        return PlanRequest(
            origin=Place(**data["origin"]),
            destination=Place(**data["destination"]),
            departure=data["departure"],
            load_lb=data["load_lb"],
            interval_miles=int(data["interval_miles"]),
            hos=data["hos"],
        )


class HeatmapRequestSerializer(serializers.Serializer):
    """Validates ``POST /api/heatmap``: route polylines as ``[[lon, lat], ...]``."""

    routes = serializers.ListField(
        child=serializers.ListField(
            child=serializers.ListField(child=serializers.FloatField(), min_length=2, max_length=2),
            min_length=2,
            max_length=MAX_POINTS_PER_ROUTE,
        ),
        min_length=1,
        max_length=MAX_ROUTES,
    )
    load_lb = LoadField()

    def validate_routes(self, routes: list) -> list:
        for route in routes:
            for lon, lat in route:
                if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                    raise serializers.ValidationError("Route points must be [lon, lat] within valid ranges.")
        return routes
