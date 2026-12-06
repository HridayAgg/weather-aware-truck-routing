import pytest
from django.core.cache import cache

from routing.services.providers import http as http_module


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    """Fresh cache per test and no real sleeping between retries."""
    cache.clear()
    monkeypatch.setattr(http_module, "sleep", lambda seconds: None)
    yield
    cache.clear()
