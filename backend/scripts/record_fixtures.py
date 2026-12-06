"""Record small real upstream responses into routing/tests/fixtures (run manually, needs network).

    PYTHONPATH=. DJANGO_SETTINGS_MODULE=config.test_settings .venv/bin/python scripts/record_fixtures.py

Chicago -> Indianapolis keeps the shape small; the Open-Meteo fixture is one location over 96 h.
"""
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import django
import httpx

django.setup()

from routing.services.geometry import via_point  # noqa: E402
from routing.services.providers.http import USER_AGENT  # noqa: E402
from routing.services.providers.open_meteo import OpenMeteoClient  # noqa: E402
from routing.services.providers.valhalla import ValhallaClient  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "routing" / "tests" / "fixtures"
ORIGIN, DESTINATION = (-87.6298, 41.8781), (-86.1581, 39.7684)
saved: dict[str, int] = {}


def save(response: httpx.Response) -> None:
    response.read()
    kind = "open_meteo" if "open-meteo" in str(response.url) else "valhalla"
    saved[kind] = saved.get(kind, 0) + 1
    body = response.json()
    if kind == "valhalla":
        name = "valhalla_primary.json" if saved[kind] == 1 else "valhalla_via.json"
    else:
        name = "open_meteo_cell.json"
        body = body[0] if isinstance(body, list) else body
    (OUT / name).write_text(json.dumps(body, separators=(",", ":")))
    print("saved", name, len(response.content), "bytes")


client = httpx.Client(headers={"User-Agent": USER_AGENT}, event_hooks={"response": [save]})
valhalla = ValhallaClient(client)
valhalla.route([ORIGIN, DESTINATION], 38000, alternates=2, source="valhalla")
time.sleep(1)
valhalla.route([ORIGIN, via_point(ORIGIN, DESTINATION, 0.08), DESTINATION], 38000, alternates=0, source="valhalla-via")
start = int(datetime.now(UTC).timestamp() // 3600 * 3600)
OpenMeteoClient(client, cache=django.core.cache.cache).fetch([(41.9, -87.65)], start, start + 95 * 3600)
print("fixture weather window starts at", datetime.fromtimestamp(start, UTC).isoformat())
