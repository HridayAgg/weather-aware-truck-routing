# HaulSafe: Weather-Aware Truck Routing

HaulSafe plans three truck-legal routes between two US places, forecasts the weather at the exact time the truck will be at each point along the road, classifies the risk with explicit wind/rain/snow/load rules, and recommends the safest route, the safest departure time and a 48-hour weather heatmap of the whole corridor.

**Live demo:** https://adad.tailb6b8fb.ts.net:8443/haulsafe/ &nbsp;|&nbsp; **One-click redeploy:** the repo ships a [`render.yaml`](render.yaml) Render blueprint (Docker runtime, free plan). New Blueprint on Render, point it at this repo, done. No API keys are needed anywhere.

![HaulSafe results view](docs/screenshots/desktop-1-results.png)

More screenshots are in [`docs/screenshots/`](docs/screenshots) (heatmap slider, wind layer, risk scrub, departure advisor, mobile bottom sheet). A timed Loom script is in [`docs/WALKTHROUGH.md`](docs/WALKTHROUGH.md).

## Features, mapped to the brief

| Requirement | How it is implemented | Where |
|---|---|---|
| Truck-legal routing, 3 route options | Valhalla `costing: truck` (gross weight sent to the router = cargo load + 35,000 lb tractor-trailer tare) with up to 2 alternates; if fewer than 3 distinct routes, via-waypoints offset perpendicular to the origin-destination line (+-8/15/25 %) are tried; OSRM is the fallback when Valhalla fails. Routes closer than 80 % overlap are dropped as duplicates. | `backend/routing/services/routes.py`, `providers/valhalla.py`, `providers/osrm.py`, `geometry.py` |
| Route names, distance, duration | Name from the two most-travelled highways in the maneuvers (`via I-80 / I-76`); distance and duration from the router | `routes.py` (`route_names`) |
| Checkpoints every 10/25/50 miles | Origin at mile 0, then every N miles, destination last | `checkpoints.py` (`sample_miles`) |
| ETA at each checkpoint | Maneuver-level time profile, linear by distance inside a maneuver | `profile.py` |
| Weather at the ETA | Hourly Open-Meteo series per 0.05-degree cell, linearly interpolated to the exact ETA | `providers/open_meteo.py`, `series.py` |
| Risk rules (wind, rain, snow, load) | Banded classification, exact boundary rules, load rules that only raise the level, a human-readable explanation per checkpoint | `risk.py` |
| Miles at each risk level, average risk | Each checkpoint owns the road from the midpoint to the previous one to the midpoint to the next one; the average is distance-weighted | `checkpoints.py` (`owned_miles`), `recommend.py` (`summarize`) |
| Recommend the best route | Lexicographic sort on no-travel miles, severe miles, high miles, average risk, duration, with plain-English reasons | `recommend.py` |
| Departure advisor | Re-evaluates all routes at +0, +2 ... +24 h from the same cached forecast | `planner.py`, `recommend.py` (`best_departure`) |
| Hours-of-service option | 30 min break after 8 h driving, 10 h reset after 11 h; shifts later ETAs; `rest_stops` are returned | `profile.py` (`Timeline`) |
| Map with routes and checkpoints | MapLibre GL, route line layers, a GPU circle layer for checkpoints coloured by level, popups | `frontend/src/components/MapView.tsx` |
| 0-48 h weather heatmap | Mercator-even corridor grid, 49 pre-rendered frames, crossfade between frames, slider with play/pause | `backend/routing/services/heatmap.py`, `frontend/src/lib/heatmap.ts`, `heatmapOverlay.ts`, `components/HeatDock.tsx` |
| Trip form with autocomplete | Debounced ARIA combobox on Photon geocoding, swap, presets, sample trips, click-the-map to set places | `components/TripForm.tsx`, `Autocomplete.tsx`, `routing/api/views.py` |
| Results and detail views | Recommendation card, three route cards with a stacked level bar, risk strip with hover scrub, checkpoint table, departure advisor | `components/Results.tsx`, `RiskChart.tsx`, `CheckpointTable.tsx`, `DepartureAdvisor.tsx` |
| Validation and errors | DRF serializers; every error is `{"error", "field"}` with 400/429/502/504 | `routing/api/serializers.py`, `errors.py` |

## Architecture

```mermaid
flowchart LR
  B[Browser<br/>React + MapLibre] -->|/api/geocode, /api/reverse| D
  B -->|POST /api/plan| D
  B -->|POST /api/heatmap| D
  subgraph D[Django + DRF, gunicorn, WhiteNoise]
    V[views + serializers] --> P[planner / heatmap]
    P --> PURE[risk, series, geometry, profile,<br/>checkpoints, recommend<br/>pure, no IO]
    P --> PR[providers<br/>timeouts, retries, backoff]
    C[(Django file cache)]
  end
  PR <--> C
  PR -->|truck route, alternates| VAL[Valhalla]
  PR -.->|fallback| OSRM[OSRM]
  PR -->|batched hourly forecast| OM[Open-Meteo]
  PR -->|geocode, reverse| PH[Photon]
  D -->|serves the built SPA| B
```

Caching: routes 1 h, weather 30 min per 0.05-degree grid cell, geocoding 24 h. Weather coordinates are snapped to the 0.05-degree grid and de-duplicated across all three routes (and the heatmap), then fetched in batches of at most 100 locations in parallel. The pure modules do no IO, so the domain rules are unit tested without a network.

## Risk rules and boundary interpretation

| Level | Wind (mph, sustained 10 m) | Rain (in/hr) | Snow (in/hr) |
|---|---|---|---|
| Low | < 25 | < 0.10 | < 0.5 |
| Moderate | 25 to < 35 | 0.10 to < 0.25 | 0.5 to < 1.0 |
| High | 35 to < 45 | 0.25 to < 0.50 | 1.0 to < 2.0 |
| Severe | 45 to < 55 | 0.50 to 1.00 | 2.0 to 3.0 |
| No Travel | >= 55 | > 1.00 | > 3.0 |

**Boundary interpretation.** The ranges in the brief share endpoints (0.25 appears in both Moderate and High). A shared endpoint belongs to the **higher** band, so every band is `[low, high)`. The two exceptions are the explicit `> 1.00` rain and `> 3.0` snow No-Travel thresholds: exactly 1.00 in/hr and exactly 3.0 in/hr stay Severe. Wind ranges are written as integers in the brief (25-34), so a continuous reading of 34.6 mph is Moderate (the band is `[25, 35)`). Weather is rounded (wind to 0.1 mph, precipitation to 0.001 in/hr) before classifying, so the number shown is the number classified. Every boundary is a parametrized test in `test_risk.py`.

**Load rules** (weight in lb) are applied after the table and never lower a level:

* wind >= 55 mph: No Travel for any load (already in the table)
* 45 <= wind < 55 and weight > 30,000 lb: No Travel
* 35 <= wind < 45 and weight > 40,000 lb: Severe

A checkpoint's level is the maximum of its wind level (after load rules), rain level and snow level. All three factor levels are kept, and the explanation names the reason, for example "Wind 47 mph + 34,000 lb load → No Travel".

## How the numbers are produced

* **Checkpoints.** The polyline is decoded and its cumulative distance rescaled to the router's reported length, so owned miles sum exactly to the route distance. Checkpoints sit at mile 0, every N miles, and at the destination (even when it is closer than N to the previous one).
* **ETAs.** Valhalla returns maneuvers with `length` and `time`. They give a cumulative (mile, seconds) profile; inside a maneuver time is linear in distance. ETAs therefore reflect slow city stretches and fast interstate instead of one average speed. OSRM routes use the per-segment `annotations.duration`.
* **Weather at the ETA.** For each checkpoint the hourly series of its grid cell is linearly interpolated between the two surrounding hours to the exact ETA. All fields are interpolated, including precipitation; the weather code takes the nearest hour.
* **Segment-mile attribution (midpoint ownership).** A checkpoint owns the road from the midpoint to its previous checkpoint to the midpoint to its next one; the origin and destination own half-segments. Its level applies to those miles. Miles per level are the sums of owned miles, and No Travel is counted separately.
* **Average risk** is the distance-weighted mean of the numeric level (0-4) over owned miles.
* **Hours of service** (optional): a 30-minute break after 8 hours of cumulative driving and a 10-hour reset after 11 hours. Rest shifts the ETAs of every later checkpoint; `duration_s` includes rest, `driving_s` does not, and `rest_stops` lists each stop with location and time.

## Recommendation order

Routes are sorted by the key `(no_travel_miles, severe_miles, high_miles, avg_risk, duration_s)`, lowest first. The brief orders the criteria Severe miles, High miles, average risk, travel time. **No-Travel miles go first as an explicit guard**: No Travel is strictly worse than Severe, so without the guard a route with 5 No-Travel miles and 0 Severe miles would beat a route with 1 Severe mile. Floats are compared with a tolerance (miles at 0.1, average risk at 0.01) so rounding noise never decides a ranking.

The response carries plain-English `reasons` that name the first tier that separated the winner from the runner-up ("Route B has 0 Severe miles vs 42 on Route A", or "All routes tie on Severe and High miles; Route C has the lowest average risk (0.31)"). The advisory is `no_travel` if the recommended route still has any No-Travel miles, `caution` if it has Severe miles, and `clear` otherwise.

**Departure advisor.** The planner evaluates all routes at departure offsets of +0, +2 ... +24 h with the same rules. One widened weather fetch covers every offset, so the extra cost is CPU only. `best_departure_offset_h` is the first offset whose best route has the minimal sort key. Offsets whose trip would leave the forecast horizon are dropped, with a warning.

## Heatmap design

* **Corridor.** A buffer of about 35 miles around all three routes. A regular grid is laid over the corridor's bounding box and **spaced evenly in Web-Mercator Y**, so a rendered image lines up with the map without distortion. The grid is sized adaptively so that at most about 180 points fall inside the corridor (spacing at least 0.1 degree); points outside the buffer are masked out and sent as nothing.
* **Data.** `POST /api/heatmap` returns a compact columnar object: the in-corridor `cells`, then per cell 49 hourly values for wind, gust, rain, snow and risk (risk uses the request's load weight). Hour 0 is the current UTC hour, not the departure.
* **Rendering.** The browser renders the 49 frames of the active layer once, up front, into small cached canvases (cols x rows pixels, transparent outside the corridor, colour from the layer's scale). Two canvas-backed raster layers sit under the route lines, created once and reused. For a fractional slider position the overlay copies the two neighbouring cached frames into the two canvases (only at hour boundaries) and sets their opacities, a crossfade with bilinear GPU resampling. Moving the slider or playing never fetches data or re-creates a layer. Layer picker: Risk, Wind, Rain, Snow, each with its own legend, plus an opacity control. The slider shows the selected route's departure and arrival hours and the time label in local time.

## Performance

Measured against the Docker container on this host (Chicago to Denver, 38,000 lb, 25-mile checkpoints, three routes, about 1,018-1,097 miles each):

| Call | Cold (empty weather cache) | Cached | Payload |
|---|---|---|---|
| `POST /api/plan` | 3.3 s | 0.30 s | 97 KB JSON |
| `POST /api/heatmap` (174 cells, 49 hours, 5 fields) | 1.0 s (after the plan; shares weather cells) | 0.13 s | 171 KB JSON |

Cold time is dominated by the upstream calls (Valhalla routes, then batched Open-Meteo). Frontend build: the app chunk is 55 KB, React 139 KB and MapLibre 1.0 MB (uncompressed, code-split). The API responses are not gzip-compressed by WhiteNoise; putting a compressing proxy in front would cut the JSON by roughly 5x.

## API reference

All JSON. Errors are `{"error": "<message>", "field": "<optional>"}` with 400, 429, 502 or 504. `/api/plan` and `/api/heatmap` are throttled to 30/min per client IP. The full contract is in [`SPEC.md`](SPEC.md).

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | `{"ok": true}` |
| `GET /api/geocode?q=Chicago` | up to 6 `{label, lat, lon}` results (Photon) |
| `GET /api/reverse?lat=..&lon=..` | `{"label": ".."}` |
| `POST /api/plan` | body: `origin`, `destination` (`lat`, `lon`, `label`), `departure` (ISO UTC), `load_lb` (0-80,000), `interval_miles` (10/25/50), `hos` (bool). Returns `routes[3]` with geometry, summary, checkpoints, rest stops; `recommended_route_id`, `reasons`, `advisory`, `departure_advisor`, `warnings`. |
| `POST /api/heatmap` | body: `routes` (arrays of `[lon, lat]`), `load_lb`. Returns the columnar 49-frame grid. |

```bash
curl -s localhost:8796/api/plan -H 'Content-Type: application/json' -d '{
  "origin": {"lat": 41.88, "lon": -87.63, "label": "Chicago, IL"},
  "destination": {"lat": 39.74, "lon": -104.99, "label": "Denver, CO"},
  "departure": "2026-12-06T14:00:00Z", "load_lb": 38000, "interval_miles": 25, "hos": false}'
```

## Run it

**Docker (production image, as deployed):**

```bash
cp .env.example .env          # then set DJANGO_SECRET_KEY
docker compose up -d --build
curl localhost:8796/api/health   # http://127.0.0.1:8796
```

The compose file binds `127.0.0.1:8796` to the container's port 8000, keeps the Django file cache in a named volume and expects a reverse proxy in front (`DJANGO_BEHIND_PROXY=1`, `DRF_NUM_PROXIES=1`), so per-IP throttling reads the client IP from `X-Forwarded-For` and the secure-proxy header is honoured. Set `CSRF_TRUSTED_ORIGINS` to your public origin and `URL_PREFIX` if you mount the app under a sub-path.

**Development mode (backend + Vite):**

```bash
# terminal 1: API on :8000
cd backend
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python manage.py runserver 127.0.0.1:8000

# terminal 2: UI on :5173, proxies /api to the API
cd frontend
npm ci && npm run dev
# a different API address: HAULSAFE_API=http://127.0.0.1:9000 npm run dev
```

**Public hosting.** The demo runs behind a Tailscale Funnel reverse proxy under the sub-path `/haulsafe` (`URL_PREFIX=/haulsafe`; the SPA uses relative URLs, so it works at any mount point, and an empty `URL_PREFIX` serves at the root); `render.yaml` provides the same on Render (free web services sleep when idle, so the first request after a pause is slow).

## Tests

| Suite | Command | Count |
|---|---|---|
| Backend (pytest, no network, recorded fixtures) | `cd backend && python -m pytest` | **306 passed** |
| Frontend (Vitest, pure utilities: geo, time, heatmap colouring) | `cd frontend && npm test` | **27 passed** |

Backend coverage by module: risk 59, recommend 40, API 44, geometry 34, providers 28, routes 27, checkpoints 18, planner 16, profile 15, series 9, heatmap 6. Risk boundaries (every band edge, 34.6 mph, 1.00 and 3.0 exactly, each load rule) are parametrized tables. CI (`.github/workflows/ci.yml`) runs the backend tests, the frontend typecheck, tests and build, and a Docker image build.

## Project structure

```
backend/
  config/            settings (env driven), urls, wsgi, test settings
  routing/api/       views (thin), serializers (validation), errors
  routing/services/  risk, series, geometry, profile, checkpoints, recommend   (pure)
                     routes, planner, heatmap, providers/                      (orchestration, IO)
  routing/tests/     unit + integration tests, recorded fixtures
frontend/src/
  api.ts, types.ts   typed client (AbortController) and API types
  components/        TripForm, Autocomplete, Results, RiskChart, CheckpointTable,
                     DepartureAdvisor, HeatDock, MapView
  lib/               geo, time, levels, heatmap (frames), heatmapOverlay (map layers)
Dockerfile, docker-compose.yml, render.yaml, .github/workflows/ci.yml
docs/                screenshots, WALKTHROUGH.md
SPEC.md              build contract and domain rules
```

## Assumptions and limitations

* **Free public APIs.** Valhalla (openstreetmap.de), OSRM demo, Open-Meteo and Photon are keyless and best-effort. They rate-limit and can be slow or down; providers retry twice with backoff on 429/5xx and the app returns readable 502/504 errors. Valhalla's public server rejects requests longer than 1,500 km straight-line, so via-waypoint offsets are clamped on very long trips.
* **Weather resolution.** Open-Meteo gives hourly data on a model grid (a few km to tens of km). Checkpoints snap to a 0.05-degree (about 3.5 mile) cell, and values are interpolated in time only, not in space. Local effects (mountain passes, gap winds) are smoothed out.
* **Sustained wind, not gusts.** Classification uses sustained 10 m wind, as the brief says. Gusts are shown but never classified, and they can be much higher.
* **Precipitation timing.** Open-Meteo's `rain` and `snowfall` are preceding-hour sums, treated as in/hr.
* **US-centric truck limits.** The 80,000 lb cap is the US federal gross limit; heights, axle limits and hazmat rules are not modelled beyond Valhalla's `weight` parameter.
* **Truck weight.** Valhalla's truck costing receives gross vehicle weight = cargo load + 35,000 lb typical tractor-trailer tare; the risk rules use the cargo load as entered.
* **Forecast window.** Departure may be at most 10 days ahead, and the whole trip must fit the 16-day forecast.
* **HOS is a simplified single driver** (the 8 h break and 11 h limit above), not a full FMCSA 14-hour-window model.

## What I would do next

* Compress API responses and send the heatmap as binary or quantised arrays.
* Interpolate weather spatially between grid cells and add gust-aware advisories.
* Weather-aware rerouting: use the risk surface as a routing cost, not only to score fixed candidates.
* Persist trips, alerts when a forecast changes, and a shareable plan link.
* Contract tests against the live providers on a schedule, and an end-to-end browser test of the slider.
