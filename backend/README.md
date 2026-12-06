# HaulSafe backend

Django 5.1 + DRF API for weather-aware truck routing. No API keys: Valhalla (truck routing, OSRM fallback),
Open-Meteo (weather) and Photon (geocoding) are all free and keyless. The contract is in `../SPEC.md`.

## Run

```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python manage.py runserver 127.0.0.1:8000          # dev
.venv/bin/gunicorn config.wsgi --bind 0.0.0.0:8000            # production style (WhiteNoise serves the SPA)
```

| Env var | Default | Purpose |
|---|---|---|
| `DJANGO_SECRET_KEY` | dev key | set in production |
| `DJANGO_DEBUG` | `0` | `1` enables debug |
| `DJANGO_ALLOWED_HOSTS` | `*` | comma separated (open for the demo) |
| `CSRF_TRUSTED_ORIGINS` | empty | comma separated origins |
| `FRONTEND_DIST` | `../frontend/dist` | built SPA; when present it is served at `/` and `index.html` answers every non-`/api` path |

`scripts/devserver.sh [port]` (re)starts a background dev server logging to `.cache/dev.log`.
Caches (routes 1 h, weather 30 min per grid cell, geocoding 24 h) live in `.cache/django`; delete it to start cold.

## Test

```bash
.venv/bin/python -m pytest        # no network; upstreams are mocked with recorded fixtures
```

`scripts/record_fixtures.py` re-records `routing/tests/fixtures/*.json` from the live services (manual, needs network).

## Endpoints

`GET /api/health`, `GET /api/geocode?q=`, `GET /api/reverse?lat=&lon=`, `POST /api/plan`, `POST /api/heatmap`.
JSON only, CSRF-exempt. `/api/plan` and `/api/heatmap` are throttled to 30/min per IP. Errors are always
`{"error": "...", "field": "..."}` with 400 (validation / no route / forecast too far ahead), 429, 502 or 504.

## Module map

```
config/                 settings (env driven), urls, wsgi, test_settings
routing/api/            views.py (thin), serializers.py (validation), errors.py (error bodies), urls.py
routing/services/
  risk.py               pure: Level enum, wind/rain/snow bands, load rules, classify()
  series.py             pure: hourly weather series, linear interpolation to an ETA
  geometry.py           pure: polyline decode, haversine, point-at-mile, Douglas-Peucker, overlap, via points, Mercator corridor grid
  profile.py            pure: (mile -> seconds) profile from maneuvers/annotations, HOS rest insertion (Timeline)
  checkpoints.py        pure: checkpoint sampling and owned miles
  recommend.py          pure: summaries, sort key, ranking, reasons, advisory, departure advisor
  routes.py             route discovery: Valhalla + via top-up (2 at a time), OSRM fallback, de-duplication, naming
  planner.py            orchestration for /api/plan (logs timing at INFO)
  heatmap.py            orchestration for /api/heatmap
  providers/            IO only: valhalla, osrm, open_meteo (batched + parallel + cached), photon, shared http helper
routing/tests/          unit tests per pure module, provider/planner/API tests on recorded fixtures
```

## Behaviour worth knowing

* **Risk bands** are `[low, high)`; a shared endpoint belongs to the higher band, except rain `> 1.00` and snow `> 3.0`
  where exactly 1.00 / 3.0 stay Severe. Load rules only ever raise the wind level. Weather is rounded
  (wind 0.1 mph, precipitation 0.001 in/hr) before classifying, so the numbers shown are the numbers classified.
* **Weather at a checkpoint** is the hourly series of its 0.05-degree cell, linearly interpolated (all fields,
  precipitation included) to the exact ETA. Weather codes use the nearest hour.
* **Ranking** is lexicographic on `(no_travel_mi, severe_mi, high_mi, avg_risk, duration_s)` with miles at 0.1 and
  risk at 0.01 resolution. The reasons name the first tier that separates the winner from the runner-up.
* **Routes**: Valhalla primary plus alternates; if fewer than three distinct routes (< 80 % of sampled points within
  1.5 mi of an existing route), via waypoints at +-8/15/25 % of the straight-line distance are tried. Valhalla's public
  server rejects requests whose straight-line length exceeds 1500 km, so on long trips the offsets are clamped to the
  largest that fits (and shrunk 15 % twice more if the server still refuses).
* **Mileage**: each route's cumulative distance is rescaled to the router's reported length so owned miles sum
  exactly to `distance_mi`. ETAs come from per-maneuver times, interpolated by distance inside a maneuver.
* **HOS** (`hos: true`): 30 min break after 8 h of driving, 10 h reset after 11 h; `duration_s` includes the rests,
  `driving_s` does not. `rest_stops` entries: `kind`, `mile`, `lat`, `lon`, `start`, `end`, `duration_s`.
* **Heatmap grid**: cell `(col, row)` is the pixel whose *centre* is `west + (col+0.5)*dlon` and, for rows, the
  Mercator-Y midpoint counted from `north`. The image bbox is exactly `west/south/east/north`.
