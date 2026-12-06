# HaulSafe walkthrough: Loom script (about 8 minutes)

Have the app open at the live URL (or `http://127.0.0.1:8796`), a code editor open at the repo, and a terminal in `backend/`.

## 0:00-0:30 Intro

*Show:* the empty state.
*Say:* "HaulSafe plans three truck-legal routes, forecasts weather at the exact time the truck reaches each point, scores the risk with the brief's rules, and recommends a route and a departure time. React and MapLibre on the front, Django on the back, one Docker image, no API keys."

## 0:30-2:30 Demo: plan a trip

*Click:* the "Chicago to Denver" sample chip, set load to 38k with the preset, keep 25 mi, press "Plan routes".
*Say:* "Routes come from Valhalla's truck profile, with the load weight sent to the router. If it cannot find three distinct routes it routes through offset waypoints, and OSRM is the fallback."
*Click:* the recommendation card, then the three route cards (hover to highlight on the map, click to select).
*Say:* "The recommendation names the tie-breaker that decided it. The stacked bar is miles by risk level, and average risk is distance-weighted."
*Click:* a checkpoint on the map, then scrub the risk strip.
*Say:* "Each checkpoint shows its ETA, interpolated weather, and why it got its level, including load rules."
*Click:* the departure advisor bars and "Use this departure". *Say:* "Same forecast, re-scored for departures every 2 hours up to 24."
*Toggle:* HOS, re-plan. *Say:* "Rest breaks shift every later ETA."

## 2:30-3:45 Demo: heatmap

*Click:* the heatmap slider, play, then switch the layer to Wind and Rain, change opacity.
*Say:* "All 49 hourly frames are pre-rendered when the data arrives. Scrubbing and playing only change the opacity of two image layers, so it is instant and smooth. The markers on the slider are this route's departure and arrival."
*Show:* the mobile layout by narrowing the window (bottom sheet).

## 3:45-5:45 Code tour: the domain core

1. `backend/routing/services/risk.py` (about 40 s). "Pure functions. Bands are `[low, high)` so a shared endpoint goes to the higher band; rain above 1.00 and snow above 3.0 are the only strict exceptions. 34.6 mph is Moderate. Load rules only raise the level." Point at `apply_load_rules` and the explanation text.
2. `checkpoints.py` (about 30 s). "`sample_miles` gives mile 0, every N, and the destination. `owned_miles` is midpoint ownership, so owned miles sum exactly to the route length."
3. `profile.py` (about 20 s). "Time profile from maneuvers, linear inside a maneuver; HOS inserts rests in a `Timeline`."
4. `recommend.py` (about 40 s). "The sort key is no-travel, severe, high, average risk, duration. The brief doesn't mention No-Travel, but it is strictly worse than Severe, so it needs to lead. Tolerance rounding avoids float noise. Reasons are built from the first tier that differs."
5. `planner.py` (about 30 s). "Orchestration only: find routes, build checkpoints, fetch weather once for all routes and all departure offsets, classify, rank, build the payload, log timings."

## 5:45-6:45 Code tour: routes, providers, heatmap

* `routes.py` and `providers/`: "Providers are IO only, with timeouts, two retries with backoff, a file cache, and typed errors that the views map to 502/504. `routes.py` handles alternates, via-point top-ups and overlap de-duplication."
* `open_meteo.py`: "Coordinates snap to a 0.05-degree grid, de-duplicate across routes, and go out in batches of at most 100, in parallel."
* `geometry.py` (`build_corridor_grid`) and `heatmap.py`: "Mercator-even rows, a corridor mask, at most about 180 points, returned columnar."
* Frontend `lib/heatmap.ts` and `lib/heatmapOverlay.ts`: "Frames cached once per layer; two canvas layers crossfade by opacity."

## 6:45-7:30 Tests

*Run:* `cd backend && .venv/bin/python -m pytest` (306 tests, a few seconds, no network), then `cd frontend && npm test` (27 tests).
*Show:* the parametrized boundary tables in `test_risk.py`, and `test_recommend.py` for the No-Travel guard case.
*Say:* "Upstream services are mocked with recorded fixtures, so the suite is deterministic."

## 7:30-8:00 Ship and wrap-up

*Show:* `Dockerfile`, `docker-compose.yml`, `render.yaml`, `.github/workflows/ci.yml`.
*Say:* "One image, behind a reverse proxy with the client IP taken from `X-Forwarded-For` for throttling, health check on `/api/health`, CI runs tests, typecheck, build and a Docker build. Limitations are in the README: free APIs, hourly model resolution, sustained wind only, US limits. Next: spatial interpolation, weather-aware rerouting, compressed payloads."
