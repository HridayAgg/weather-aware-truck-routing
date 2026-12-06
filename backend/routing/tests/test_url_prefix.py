"""URL_PREFIX: the whole app (API, SPA, bundles) can be mounted under a sub-path such as /haulsafe."""
import importlib

import pytest
from django.test import Client
from django.urls import clear_url_caches

import config.settings as app_settings
import config.urls as app_urls


@pytest.fixture
def mounted(settings, tmp_path):
    """Reload the URLconf under a prefix, then restore the root-mounted one."""
    (tmp_path / "index.html").write_text("<html>spa</html>")
    settings.FRONTEND_DIST = tmp_path

    def mount(prefix: str) -> Client:
        settings.URL_PREFIX = prefix
        importlib.reload(app_urls)
        clear_url_caches()
        return Client()

    yield mount
    settings.URL_PREFIX = ""
    importlib.reload(app_urls)
    clear_url_caches()


def test_everything_moves_under_the_prefix(mounted):
    client = mounted("/haulsafe")
    assert client.get("/haulsafe/api/health").json() == {"ok": True}
    assert client.get("/haulsafe/").content == b"<html>spa</html>"
    assert client.get("/haulsafe/trip/42").content == b"<html>spa</html>"
    assert client.get("/haulsafe/api/missing").json() == {"error": "Unknown API endpoint."}


def test_unprefixed_paths_are_not_served(mounted):
    client = mounted("/haulsafe")
    assert client.get("/api/health").status_code == 404
    assert client.get("/trip/42").status_code == 404


def test_prefix_without_trailing_slash_redirects(mounted):
    response = mounted("/haulsafe").get("/haulsafe")
    assert response.status_code == 302 and response["Location"] == "/haulsafe/"


def test_bare_root_redirects_to_prefix(mounted):
    response = mounted("/haulsafe").get("/")
    assert response.status_code == 302 and response["Location"] == "/haulsafe/"


def test_root_mount_still_works_when_unset(mounted):
    client = mounted("")
    assert client.get("/api/health").json() == {"ok": True}
    assert client.get("/").content == b"<html>spa</html>"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("", ""), ("/", ""), ("haulsafe", "/haulsafe"), ("/haulsafe/", "/haulsafe"), ("/a/b", "/a/b")],
)
def test_prefix_is_normalised_and_drives_the_static_url(monkeypatch, raw, expected):
    monkeypatch.setenv("URL_PREFIX", raw)
    try:
        reloaded = importlib.reload(app_settings)
        assert reloaded.URL_PREFIX == expected
        assert reloaded.STATIC_URL == f"{expected}/assets/"
    finally:
        monkeypatch.delenv("URL_PREFIX", raising=False)
        importlib.reload(app_settings)
