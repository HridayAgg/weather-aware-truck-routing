"""Process-wide provider singletons sharing one pooled HTTP client."""
from __future__ import annotations

from functools import lru_cache

import httpx

from .http import build_client
from .open_meteo import OpenMeteoClient
from .osrm import OsrmClient
from .photon import PhotonClient
from .valhalla import ValhallaClient


@lru_cache(maxsize=1)
def http_client() -> httpx.Client:
    return build_client()


@lru_cache(maxsize=1)
def weather_client() -> OpenMeteoClient:
    return OpenMeteoClient(http_client())


@lru_cache(maxsize=1)
def geocoder() -> PhotonClient:
    return PhotonClient(http_client())


@lru_cache(maxsize=1)
def valhalla_client() -> ValhallaClient:
    return ValhallaClient(http_client())


@lru_cache(maxsize=1)
def osrm_client() -> OsrmClient:
    return OsrmClient(http_client())
