"""Photon geocoding and reverse geocoding (keyless), cached for a day."""
from __future__ import annotations

import logging

import httpx
from django.core.cache import BaseCache, caches

from .http import request_json

logger = logging.getLogger(__name__)

SEARCH_URL = "https://photon.komoot.io/api/"
REVERSE_URL = "https://photon.komoot.io/reverse"
TIMEOUT_S = 10.0
CACHE_TTL_S = 24 * 3600
RESULT_LIMIT = 6


class PhotonClient:
    def __init__(self, http: httpx.Client, cache: BaseCache | None = None) -> None:
        self._http = http
        self._cache = cache if cache is not None else caches["default"]

    def search(self, query: str) -> list[dict]:
        key = f"photon:q:{query.strip().lower()}"
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        data = request_json(
            self._http, "GET", SEARCH_URL,
            params={"q": query, "limit": RESULT_LIMIT, "lang": "en"}, service="Geocoding", timeout=TIMEOUT_S,
        )
        results = [r for r in map(_to_result, data.get("features", [])) if r]
        self._cache.set(key, results, CACHE_TTL_S)
        return results

    def reverse(self, lat: float, lon: float) -> str:
        key = f"photon:r:{lat:.4f}:{lon:.4f}"
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        data = request_json(
            self._http, "GET", REVERSE_URL,
            params={"lat": lat, "lon": lon, "lang": "en"}, service="Geocoding", timeout=TIMEOUT_S,
        )
        results = [r for r in map(_to_result, data.get("features", [])) if r]
        label = results[0]["label"] if results else f"{lat:.4f}, {lon:.4f}"
        self._cache.set(key, label, CACHE_TTL_S)
        return label


def _to_result(feature: dict) -> dict | None:
    try:
        lon, lat = feature["geometry"]["coordinates"][:2]
    except (KeyError, TypeError, ValueError):
        return None
    props = feature.get("properties", {})
    parts: list[str] = []
    for value in (props.get("name"), props.get("street"), props.get("city"), props.get("state"), props.get("country")):
        if value and value not in parts:
            parts.append(value)
    if not parts:
        return None
    return {"label": ", ".join(parts), "lat": lat, "lon": lon}
