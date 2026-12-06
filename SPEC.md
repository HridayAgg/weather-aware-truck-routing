# HaulSafe: Weather-Aware Truck Routing (build spec / API contract)

This is the source of truth for both the backend (Django) and frontend (React) agents.
It is an assessment for a Full Stack Developer role, graded as follows:
40% routes, weather, risk and recommendation logic; 40% UI, map and heatmap smoothness
and performance; 15% code quality; 5% docs. **Correctness and clarity matter more than extras.**

## Stack
- Backend: Python 3.12, Django 5.1, Django REST Framework, `httpx` (connection pooling plus
  concurrent requests through `ThreadPoolExecutor` or async), Django cache (FileBasedCache
  under `backend/.cache`; tests use LocMem), pytest + pytest-django. No database models are
  needed (SQLite for Django internals only).
- Frontend: Vite + React 18 + TypeScript (strict), MapLibre GL JS (no API key needed) with
  OpenFreeMap tiles (`https://tiles.openfreemap.org/styles/positron`), and plain CSS modules or
  one CSS file with design tokens. No UI kit is required. Vitest for unit tests of pure utilities.
- Production: one Docker image. A multi-stage build compiles the frontend, and Django serves the
  SPA plus `/api/*` through gunicorn with WhiteNoise. Port 8000 inside the container.
- No API keys are required anywhere. All third-party services are free and keyless:
  - Routing: Valhalla public server `https://valhalla1.openstreetmap.de/route` with `costing: "truck"`
    (truck-legal routing; set the `weight` in metric tons from the load), `alternates: 2`,
    `units: "miles"`. Fallback: OSRM demo `https://router.project-osrm.org/route/v1/driving/...?alternatives=3&overview=full&geometries=polyline6&annotations=duration,distance`.
  - Geocoding/autocomplete: Photon `https://photon.komoot.io/api/?q=...&limit=6` (proxied by backend; send a proper User-Agent `HaulSafe/1.0 (assessment demo)`).
    Reverse geocoding (map click): `https://photon.komoot.io/reverse?lat=..&lon=..`.
  - Weather: Open-Meteo `https://api.open-meteo.com/v1/forecast` with multiple coordinates per request
    (comma-separated latitude/longitude lists, chunk ≤ 100 locations), `hourly=wind_speed_10m,wind_gusts_10m,rain,snowfall,precipitation,temperature_2m,weather_code`,
    `wind_speed_unit=mph`, `precipitation_unit=inch` (which makes snowfall inches), `timeformat=unixtime`, `timezone=GMT`,
    plus `start_hour`/`end_hour` (ISO, GMT) or `forecast_days` to cover the needed window.

## Domain rules (must be exact; unit test every boundary)

Risk levels, ordered: `LOW=0, MODERATE=1, HIGH=2, SEVERE=3, NO_TRAVEL=4`.

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind (sustained 10 m, mph) | < 25 | 25 – <35 | 35 – <45 | 45 – <55 | ≥ 55 |
| Rain (in/hr) | < 0.10 | 0.10 – <0.25 | 0.25 – <0.50 | 0.50 – ≤1.00 | > 1.00 |
| Snow (in/hr) | < 0.5 | 0.5 – <1.0 | 1.0 – <2.0 | 2.0 – ≤3.0 | > 3.0 |

How boundaries are read: the PDF ranges share endpoints (for example 0.25 sits in both Moderate and High). A shared
endpoint belongs to the **higher** band, except for the explicit `> 1.00` and `> 3.0` No-Travel thresholds,
where exactly 1.00 and 3.0 stay Severe. Wind ranges are integers in the PDF (25–34), so 34.6 mph is Moderate
(the band is `[25, 35)`).

Load rules (weight in lb, applied after the table, never lowering a level):
- wind ≥ 55 → NO_TRAVEL for any load (already in the table)
- 45 ≤ wind < 55 and weight > 30,000 → NO_TRAVEL
- 35 ≤ wind < 45 and weight > 40,000 → SEVERE

Checkpoint level = max(wind level after load rules, rain level, snow level). Keep each factor's
level so the UI can show *why* a level applies, for example "Wind 47 mph + 34,000 lb load → No Travel".

Sustained wind (`wind_speed_10m`) is what we classify. Gusts are shown for information only. Rain
is Open-Meteo `rain` (liquid, preceding-hour sum, so in/hr). Snow is Open-Meteo `snowfall` (preceding-hour sum, inches).

## Routes
- Return **exactly 3** route options when at all possible:
  1. Valhalla truck route + its alternates (up to 3).
  2. If fewer than 3, synthesise more by routing through a via waypoint offset perpendicular
     to the origin→destination line at the midpoint (try ±8%, ±15%, ±25% of the straight-line distance, in order),
     and keep a candidate only if it is meaningfully distinct (< 80% overlap of sampled points within
     ~1.5 miles of an existing route). Dedupe.
  3. If Valhalla fails entirely, use OSRM with the same top-up strategy.
  Label each route with a short name from its dominant roads (Valhalla maneuvers `street_names`; take the 2 most-travelled
  highway names, for example "via I-80 / I-76"), a distance in miles, and a duration in seconds.
- Geometry: decode the polyline6 into `[lon, lat]` pairs. Simplify for transport (Douglas–Peucker to ~0.0005°,
  keeping cumulative distance/time intact) so the payload stays small.
- **Time along route:** build a cumulative (distance_mi, elapsed_s) profile for the polyline from the Valhalla
  maneuvers (each has `length` and `time` plus `begin_shape_index`/`end_shape_index`). Interpolate time inside a maneuver
  linearly by distance. (For OSRM use the per-segment `annotations.duration`.) This means ETAs reflect real road
  speeds (slow city stretches, fast interstate), not an average speed.
- Optional HOS toggle (`hos: true`): insert FMCSA Hours-of-Service rest: a 30-min break after 8 h cumulative
  driving and a 10-h off-duty reset after 11 h of driving. Rest shifts the ETAs of every later checkpoint. Report
  `rest_stops` with location and time. Default false.

## Checkpoints
- `interval_miles` ∈ {10, 25, 50} (validate). Checkpoint 0 is the origin (mile 0), then every N miles
  along the route, then the destination (last, even if it is closer than N to the previous one).
- `eta` = departure + elapsed time at that distance (+ HOS rest if enabled). Use ISO-8601 UTC in the API.
- Weather at a checkpoint = Open-Meteo hourly series at that point, **linearly interpolated to the exact ETA**
  between the two surrounding hours (precip fields are interpolated too; document this).
- For performance and API budget, snap weather fetch coordinates to a 0.05° grid and
  dedupe across all 3 routes. Cache each grid cell's hourly series for 30 min, keyed by cell and window.
- **Segment-miles attribution:** each checkpoint "owns" the road from the midpoint to its previous checkpoint to
  the midpoint to its next one (origin and destination own half-segments). Its level applies to those miles.
  Severe miles = sum of owned miles where level == SEVERE. Same for High, Moderate and Low. NO_TRAVEL miles are counted
  separately.
- **Average risk** = distance-weighted mean of numeric level (0–4) over owned miles.

## Recommendation (lexicographic, exactly as the brief says, plus an explicit No-Travel guard)
Sort key per route: `(no_travel_miles, severe_miles, high_miles, avg_risk, duration_s)`.
- The brief's order is Severe miles → High miles → average risk → travel time. No-Travel is strictly worse
  than Severe, so it goes first as a guard. Without it, a route with 5 No-Travel miles and 0 Severe miles would
  beat a route with 1 Severe mile.
- Compare floats with a tolerance: miles rounded to 0.1, avg_risk rounded to 0.01.
- Return `recommended_route_id` plus `reasons`: plain-English strings that explain the decision by
  naming the tie-breaker that decided it, for example "Route B has 0 Severe miles vs 42 on Route A." or
  "All routes tie on Severe and High miles; Route C has lowest average risk (0.31)."
- If the recommended route still has any NO_TRAVEL miles, set `advisory.level = "no_travel"` with a clear warning.
  If it has severe miles, set `advisory.level = "caution"`. Otherwise use "clear".
- **Departure advisor** (cheap; reuses the cached series): re-evaluate all routes for departure offsets
  of +0, +2, +4 … +24 h (every 2 h), using the same rules. Return the per-offset best route summary plus
  `best_departure_offset_h` (the first offset whose best route has the minimal sort key). Only fetch extra weather
  hours if the window needs it, since one widened fetch covers all offsets.

## Heatmap (corridor, 0–48 h)
- Build a corridor polygon = union buffer (~35 miles) around all 3 route geometries. Lay a regular grid
  over the corridor bbox, **spaced evenly in Web-Mercator Y** (so an image overlay lines up), sized adaptively so that
  in-corridor points stay ≤ ~180 (and the spacing is ≥ 0.1°). Keep only points within the corridor buffer.
- Fetch hourly 0–48 h (49 frames, hour 0 = the current UTC hour floor, **not** the departure) for those points
  (same snapping/caching/batching).
- Response gives a compact columnar format:
  ```json
  {
    "start_time": "2026-12-06T10:00:00Z", "hours": 49,
    "grid": {"west":..,"south":..,"east":..,"north":..,"cols":C,"rows":R},
    "cells": [[col,row], ...],           // only in-corridor cells
    "wind":  [[h0..h48 per cell], ...],  // mph, 1 decimal
    "gust":  [[...]], "rain": [[...]], "snow": [[...]], // in/hr, 2–3 decimals
    "risk":  [[...]]                      // 0–4 ints with load rules applied for the request weight
  }
  ```
  Rows are ordered north→south in Mercator-even steps; `row 0` = north edge.
- Endpoint is separate (`POST /api/heatmap`) so the UI can show routes first and stream the heatmap after.

## API
All JSON. Errors: `{"error": "<human message>", "field": "<optional>"}` with 400/502/504.

`GET /api/geocode?q=Chicago` → `{"results":[{"label":"Chicago, Illinois, United States","lat":..,"lon":..}]}`.
`GET /api/reverse?lat=..&lon=..` → `{"label": "..."}`.
`GET /api/health` → `{"ok": true}`.

`POST /api/plan`
```json
{
  "origin": {"lat": 41.88, "lon": -87.63, "label": "Chicago, IL"},
  "destination": {"lat": 39.74, "lon": -104.99, "label": "Denver, CO"},
  "departure": "2026-12-06T14:00:00Z",
  "load_lb": 38000,
  "interval_miles": 25,
  "hos": false
}
```
Validation: lat in [-90, 90], lon in [-180, 180]; origin ≠ destination (straight line > 1 mile); load_lb in
[0, 80000] (above 80,000 lb is the US federal gross limit, so reject it with a clear message); departure no earlier
than now − 1 h and no later than now + 10 days (Open-Meteo horizon is 16 days); the trip's ETA must fit the window
(otherwise error "Forecast unavailable that far ahead"); interval ∈ {10, 25, 50}.

Response:
```json
{
  "request": {...echo, normalised...},
  "generated_at": "...Z",
  "routes": [
    {
      "id": "A", "name": "via I-80 / I-76", "source": "valhalla" | "valhalla-via" | "osrm",
      "distance_mi": 1018.5, "duration_s": 56693, "arrival": "...Z",
      "geometry": [[lon,lat], ...],
      "summary": {
        "miles_by_level": {"LOW": 900.1, "MODERATE": 80.0, "HIGH": 30.0, "SEVERE": 8.4, "NO_TRAVEL": 0},
        "avg_risk": 0.21, "max_level": "SEVERE", "worst_checkpoint_index": 17,
        "rank": 1, "sort_key": [0, 8.4, 30.0, 0.21, 56693]
      },
      "checkpoints": [
        {
          "index": 0, "mile": 0.0, "lat": .., "lon": .., "eta": "...Z", "elapsed_s": 0,
          "weather": {"wind_mph": 12.3, "gust_mph": 20.1, "rain_in_hr": 0.0, "snow_in_hr": 0.0, "temp_f": 31.2, "weather_code": 3},
          "level": "LOW",
          "factors": {"wind": "LOW", "rain": "LOW", "snow": "LOW"},
          "explanation": ["Wind 12 mph: Low", "No precipitation"],
          "load_rule_applied": null,
          "owned_miles": 12.5
        }
      ],
      "rest_stops": []
    }
  ],
  "recommended_route_id": "B",
  "reasons": ["..."],
  "advisory": {"level": "clear" | "caution" | "no_travel", "message": "..."},
  "departure_advisor": {
    "best_departure_offset_h": 6,
    "options": [{"offset_h": 0, "departure": "...Z", "best_route_id": "B", "severe_miles": 8.4, "high_miles": 30.0, "no_travel_miles": 0, "avg_risk": 0.21, "duration_s": 56693}]
  },
  "warnings": ["Only 2 distinct truck routes exist; showing 2."]
}
```

`POST /api/heatmap` takes `{ "routes": [[[lon,lat],...], ...], "load_lb": 38000 }` and returns the heatmap object above.

## Backend layout (code quality is graded)
```
backend/
  manage.py, pyproject.toml or requirements.txt, pytest.ini
  config/ (settings.py using env vars, urls.py, wsgi.py)
  routing/                     # Django app
    api/ views.py, serializers.py, urls.py
    services/
      risk.py          # pure: classify(weather, load_lb) -> CheckpointRisk; level enums
      geometry.py      # pure: polyline decode, haversine, cumulative distance, interpolate point at mile, simplify, buffer/grid
      profile.py       # pure: time profile from maneuvers/annotations; HOS insertion
      checkpoints.py   # pure: sample checkpoints at interval, owned miles
      recommend.py     # pure: summaries, sort key, reasons, advisory, departure advisor
      providers/ valhalla.py, osrm.py, open_meteo.py, photon.py   # IO only, with timeouts + retries + cache
      planner.py       # orchestration
      heatmap.py
    tests/  (pytest; unit tests for every pure module, boundary tables via parametrize;
             planner/integration tests with providers mocked using recorded fixtures; no network in tests)
```
Pure logic stays free of IO. Providers use timeouts (routing 20 s, weather 15 s), 2 retries with backoff
on 429/5xx, and raise typed errors that views map to 502/504 with readable messages.

## Frontend requirements (40% of grade: smoothness, performance, clarity)
- Layout: full-height map with a left panel (≈ 400 px; becomes a bottom sheet under 768 px). The panel holds:
  - **Trip form:** origin/destination autocomplete (debounced 250 ms, keyboard navigable, ARIA combobox), a swap button,
    departure datetime-local (defaulting to the next whole hour, local time, sent as UTC), load weight in lb (number +
    quick presets 10k/26k/34k/45k/80k), a 10/25/50 mi segmented control, an HOS toggle, and a "Plan routes" button.
    A row of "Try a sample" chips (Chicago→Denver, Dallas→Atlanta, Seattle→Salt Lake City) fills the form.
    Clicking the map can set origin/destination (reverse geocoded).
  - **Results:** a recommendation card at the top (recommended route, `reasons`, advisory banner coloured by level),
    then 3 route cards (name, distance, duration, arrival, a stacked bar showing miles by level, avg risk, a
    "Recommended" badge). Hovering a card highlights its route on the map, and clicking selects it.
  - **Selected route detail:** a risk strip/elevation-style chart along mileage, coloured by level, with a hover
    scrub that syncs a marker on the map. Below it, a checkpoint table (mile, ETA local time, wind/gust, rain, snow,
    level pill, explanation tooltip). Virtualise or cap rendering if > 150 rows.
  - **Departure advisor:** a compact bar chart of best-route risk per departure offset, with the best one highlighted and a
    "Use this departure" button that re-plans.
- Map:
  - The 3 routes are drawn as line layers. Non-selected routes are muted grey, and the selected route has a casing.
    Optionally colour the selected route's segments by checkpoint level (line-gradient or per-segment features).
  - Checkpoint markers are a circle layer coloured by level (GPU layer, not DOM markers), with a popup on click
    (ETA, weather, level, explanation). Origin/destination are pins. Fit bounds on result.
  - **Heatmap overlay:** request `/api/heatmap` after `/api/plan` resolves. Render each frame to an offscreen canvas
    (cols×rows pixels, colour per value, transparent outside the corridor), upscale with bilinear smoothing, and show it
    as a MapLibre `image`/`canvas` source under the route lines. A **0–48 h slider** with a play/pause button and
    keyboard support shows the time label in local time ("Sat 14:00 · +6 h"). Moving the slider must be instant:
    pre-render all 49 frames (as ImageBitmap/canvas) when data arrives, and blend adjacent frames for fractional
    positions during playback (crossfade with two image layers) so animation is smooth. A layer picker
    offers Risk (default), Wind, Rain, Snow, each with its own legend scale. There is also an opacity control.
  - Show a vertical marker on the slider for the selected route's departure and arrival hours.
- States: skeleton/loading per section, readable error toasts (from API `error`), an empty state that explains the tool.
- Quality: TypeScript types mirror the API, there are no `any`, a typed `api.ts` client uses AbortController to cancel stale
  requests, `useMemo` is used for derived data, the map instance stays in a ref, and data updates use `setData`/`updateImage`, never re-creating layers.
- Accessibility: visible focus states, colour plus text labels for levels (not colour alone), and `prefers-reduced-motion` support.
- Visual design: calm and professional, a light Notion/Linear-like UI (neutral greys, one accent), Inter or
  system font, 8 px spacing scale, subtle shadows, no glow/glass/gradient blobs. Level colours: Low #2E9E5B,
  Moderate #E3B505, High #F08A24, Severe #D7263D, No Travel #6B1E9E (purple-black). These must stay readable on the light map.
- Local dev: Vite proxies `/api` → `http://127.0.0.1:8000`.
