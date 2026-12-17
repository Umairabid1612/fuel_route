# FuelRoute

Cost-aware fuel stop planning on fixed US truck routes — Django/PostGIS API, React map UI, and Geoapify truck routing.

## Demo URLs

| Surface | URL (default local ports) |
|---------|---------------------------|
| **Map UI** | **http://127.0.0.1:8080** (set `FRONTEND_PORT` in `.env` if 8080 is taken) |
| **Swagger UI** | **http://127.0.0.1:8080/api/docs/** (same origin via Nginx; direct API: **http://127.0.0.1:8001/api/docs/**) |
| **OpenAPI schema** | `/api/schema/` on either host above |
| **Health** | `GET /health/` |

**Loom walkthrough:** _[add your Loom link before submission]_

## Architecture

```mermaid
flowchart LR
  Browser["Browser"]
  Nginx["frontend :8080\nNginx + SPA"]
  API["web :8000\nDjango + Gunicorn"]
  PG[("PostGIS + cache table")]
  Geo["Geoapify\ntruck route + geocode"]

  Browser --> Nginx
  Nginx -->|"/api/*, /health"| API
  Nginx -->|static assets| Browser
  API --> PG
  API --> Geo
```

- **Station data** is imported from the assessment CSV plus offline ATP/Census coordinate matching (no runtime geocoding of stations).
- **Routes and geocodes** are cached in PostgreSQL (`DatabaseCache`); repeated identical trips avoid provider calls.
- **Optimization** runs on the fixed truck polyline with corridor-priced stations (median CSV price per OPIS ID).

## Stack (pinned — verified 2026-12-15)

| Component | Version |
|---|---|
| Python | 3.13 (`python:3.13-slim-trixie` image) |
| Django | 6.1.4 |
| Django REST Framework | 3.18.2 |
| drf-spectacular | 0.28.0 |
| PostgreSQL / PostGIS | 16 / 3.4 (`postgis/postgis:16-3.4`) |
| psycopg | 3.2.9 |
| GeoDjango deps | GDAL 3.10.3 (Debian trixie) |
| Shapely / pyproj | 2.2.0 / 3.8.0 |
| HTTPX | 0.28.1 |

Routing provider: **Geoapify** (truck mode, routing + endpoint geocoding).

## Prerequisites

- Docker and Docker Compose
- Private assessment CSV at `data/input/fuel-prices-for-be-assessment.csv` (not in git)
- `.env` copied from `.env.example`, with `SECRET_KEY` and `GEOAPIFY_API_KEY` for live routing. Do not commit `.env`.

## Reference data (one-time)

`data/processed/atp-match-full.csv` (station coordinates) is derived from the private CSV plus pinned public data: All the Places run `2026-12-05-13-32-33` (CC0) and Census 2024 boundaries. The script downloads about 125 MB once, verifies SHA-256 against `scripts/manifests/`, and runs the matcher. It needs no API key and does no geocoding.

```bash
docker compose build web
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/app" -w /app --entrypoint sh \
  fuelroute-web scripts/bootstrap_reference_data.sh
```

## Quick start

```bash
docker compose up -d --build
# API: WEB_PORT (default 8001) → container 8000
# UI: FRONTEND_PORT (default 8080) → container 8080

docker compose exec web python manage.py import_fuel_stations \
  --file data/input/fuel-prices-for-be-assessment.csv

docker compose exec web python manage.py import_station_coordinates \
  --file data/processed/atp-match-full.csv

curl -s http://127.0.0.1:8001/health/ | jq .

curl -sS http://127.0.0.1:8001/api/v1/routes/optimize/ \
  -H 'Content-Type: application/json' \
  -d '{"start":{"lat":32.7767,"lon":-96.797},"finish":{"lat":30.2672,"lon":-97.7431}}' \
  | jq '{feasible, distance_m: .route.distance_m, purchase_usd: .fuel_plan.total_purchase_expenditure_usd, http: .metadata.external_calls.http_attempts}'

docker compose exec web python manage.py station_quality_report
docker compose exec web pytest -q
```

Re-running either import command is idempotent (no duplicate observations or batches).

### Map UI

Nginx serves the React build and proxies `/api/` and `/health/` to Gunicorn so the browser uses one origin and never sees the routing API key.

Shared trips: `map_url` in an optimize response points to `/plan/<token>` (no coordinates in the query string). `GET /api/v1/routes/plans/<token>/` returns the cached body without calling the router or optimizer. Tokens live in the database cache for **1800 seconds**, then return 404 `plan_expired`. Paste JSON into **Import JSON** if a link has expired.

Basemap: OpenFreeMap (OpenMapTiles / OpenStreetMap), separate from Geoapify routing. Detour connectors on the map are dashed estimates, not confirmed roads.

Local UI without the frontend image (API on 8001):

```bash
cd frontend && npm ci && npm run dev
```

## Optimize API

- `POST /api/v1/routes/optimize/` — use **Try it out** in Swagger; examples include coordinate-based (Dallas → Austin) and address-based (Chicago → Dallas, 37.5 gal).
- Coordinate trips use **1** provider HTTP attempt; address trips use up to **3** (2 geocodes + 1 route). Identical repeated trips hit Django cache → **0** new provider calls.
- Response includes **GeoJSON** route geometry for map display.
- Optional: `initial_fuel_gallons` (default 50), `initial_fuel_price_per_gallon`, `reserve`, `corridor_miles` (default 1).

Cached API latency harness (after imports, recorded fixture replay):

```bash
docker compose exec web python benchmarks/api.py --iterations 20
```

## Routing and corridor candidates

Library entry point (same pipeline the API uses). From `docker compose exec web python manage.py shell`:

```python
from routing.services.route_corridor import build_route_corridor
r = build_route_corridor({"lat": 41.8781, "lon": -87.6298}, "Minneapolis, MN")
r.route.distance_m, len(r.corridor.candidates), r.stats.as_dict(), r.timings_ms
```

- Endpoints must be in the contiguous US.
- Candidates are accepted, priced stations within the corridor (default 1 mile), with distance along the road, lateral offset, estimated detour (lower bound), and provenance.
- Route data © OpenStreetMap contributors, via Geoapify.

Offline benchmark (replays recorded routes, no credits):

```bash
docker compose exec web python benchmarks/routing_geospatial.py --iterations 50
```

## Fuel optimization (assumptions)

Fixed **10 MPG**, **50 gal** tank, optional **`initial_fuel_gallons`** (0–50). The API minimizes **modeled USD purchases** on the supplied **Geoapify truck route** using **median CSV prices** at ATP-matched coordinates inside a **1 mi** corridor (configurable). Detours are **2× lateral offset** (straight-line lower bound), not verified road legs.

| Layer | Role | Optimality |
|-------|------|------------|
| `fixed_route_plan` | Zero-detour greedy (next strictly cheaper station) | Matches SciPy `linprog` oracle on test fixtures |
| `detour_aware_plan` | DP chooses visits, then same greedy | Compared to MILP oracle on small instances |
| Production response | `detour_aware_plan` + independent replay validation | Not claimed optimal vs all real-world roads/prices |

`initial_fuel_price_per_gallon` values consumed on-board fuel only when sent; purchase totals exclude it.

## Measured performance (2026-12-16, private DB, recorded routes)

| Harness | p50 | p95 | Notes |
|---------|----:|----:|-------|
| `plan_trip` NY→LA (116 candidates) | 2.0 ms | 2.1 ms | `benchmarks/optimizer.py`, 30 iters |
| Cached `POST /optimize/` (APIClient) | 17 ms | 24 ms | Dallas→Austin, 0 provider calls |
| Same via Nginx `:8080` (warmed) | 36 ms | 38 ms | Host → frontend proxy → Gunicorn |

HTTP stack harness (local): `python benchmarks/http_stack.py` (see module docstring).

## Known limitations

- Station coordinates: offline ATP/Census match only (~35% US OPIS IDs optimization-eligible).
- Prices: median of distinct CSV observations per ID — not live retail.
- Detours and corridor access are estimates; savings vs baseline use the same assumptions.
- Geoapify quota: ≤3 HTTP attempts per trip (2 geocode + 1 route for addresses); map tiles are separate.

## Tests

| Suite | Result |
|-------|--------|
| `docker compose exec web pytest -q` | **285 passed** (incl. fractional `initial_fuel_gallons` API regression) |
| `ruff check config stations routing tests benchmarks` | clean |
| Frontend Vitest | **17 passed** |
| Playwright | **5 passed**, **5 skipped** (project filters) |
| `npm run typecheck` + production build | clean |

`pytest` uses synthetic fixtures and mocked HTTP; no private CSV or live Geoapify in CI. One integration test replays recorded routes against imported station data and **skips** when `data/` is absent.

## Documentation

This repository publishes **only this README** as Markdown. Local notes and reports under `docs/` are **gitignored** and are not part of the submission.