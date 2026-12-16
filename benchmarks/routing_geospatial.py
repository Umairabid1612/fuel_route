"""Phase 2 benchmark: route normalization, cache, PostGIS corridor query and chainage.

Uses the four recorded Phase 0 Geoapify responses through the offline fixture transport (no
network) against the configured database. Run inside the web container:

    python benchmarks/routing_geospatial.py --iterations 50
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

import numpy as np  # noqa: E402
import shapely  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.db import connection  # noqa: E402
from django.test.utils import CaptureQueriesContext  # noqa: E402
from pyproj import Transformer  # noqa: E402

from routing.services.corridor import corridor_query_params, corridor_sql  # noqa: E402
from routing.services.geoapify import CallBudget, CallStats, cache_key  # noqa: E402
from routing.services.geometry import (  # noqa: E402
    chunked_multilinestring,
    locate_points,
    normalize_route,
    radii_of_curvature,
)
from routing.services.locations import LatLon  # noqa: E402
from routing.services.recorded import load_recorded, recorded_client, recorded_params  # noqa: E402
from routing.services.route_corridor import build_route_corridor, corridor_candidates  # noqa: E402
from stations.models import PhysicalLocation  # noqa: E402

CORRIDOR_M = 1609.344


def pct(values: list[float]) -> dict[str, float]:
    arr = np.asarray(values)
    return {
        "n": int(arr.size),
        "p50": round(float(np.percentile(arr, 50)), 2),
        "p95": round(float(np.percentile(arr, 95)), 2),
        "max": round(float(arr.max()), 2),
    }


def timed(fn, iterations: int, warmup: int = 3) -> tuple[list[float], object]:
    out = None
    for _ in range(warmup):
        out = fn()
    samples = []
    for _ in range(iterations):
        t0 = time.perf_counter()
        out = fn()
        samples.append((time.perf_counter() - t0) * 1000)
    return samples, out


def endpoints(payload: dict) -> tuple[LatLon, LatLon]:
    a, b = recorded_params(payload)["waypoints"].split("|")
    return LatLon(*map(float, a.split(","))), LatLon(*map(float, b.split(",")))


def brute_force_lateral(route, lats, lons) -> np.ndarray:
    """Baseline: every candidate against every segment (vectorized per candidate)."""
    seg = route.segment_starts()
    ax, ay, bx, by = route.lon[seg], route.lat[seg], route.lon[seg + 1], route.lat[seg + 1]
    m_rad, n_rad = radii_of_curvature(lats)
    out = np.empty(lats.size)
    for i in range(lats.size):
        kx = n_rad[i] * np.cos(np.radians(lats[i])) * np.pi / 180
        ky = m_rad[i] * np.pi / 180
        x1, y1 = (ax - lons[i]) * kx, (ay - lats[i]) * ky
        x2, y2 = (bx - lons[i]) * kx, (by - lats[i]) * ky
        dx, dy = x2 - x1, y2 - y1
        len2 = dx * dx + dy * dy
        t = np.clip(np.where(len2 > 0, -(x1 * dx + y1 * dy) / np.where(len2 > 0, len2, 1), 0), 0, 1)
        out[i] = np.hypot(x1 + t * dx, y1 + t * dy).min()
    return out


def single_geography_query(route) -> tuple[str, dict]:
    wkb = shapely.to_wkb(shapely.multilinestrings([shapely.linestrings(p) for p in route.parts()]))
    sql = f"""SELECT id FROM {PhysicalLocation._meta.db_table}
              WHERE ST_DWithin(coordinates,
                               ST_GeomFromWKB(%(route)s, 4326)::geography, %(radius)s)"""
    return sql, {"route": wkb, "radius": CORRIDOR_M}


def chunk_query(route, chunk: int) -> tuple[str, dict]:
    wkb = shapely.to_wkb(chunked_multilinestring(route, chunk))
    sql = f"""WITH chunks AS (SELECT (ST_Dump(ST_GeomFromWKB(%(route)s, 4326))).geom::geography g)
              SELECT DISTINCT pl.id FROM chunks
              JOIN {PhysicalLocation._meta.db_table} pl
                ON ST_DWithin(pl.coordinates, chunks.g, %(radius)s)"""
    return sql, {"route": wkb, "radius": CORRIDOR_M}


def run_sql(sql: str, params: dict) -> list:
    with connection.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def explain(sql: str, params: dict) -> dict:
    with connection.cursor() as cur:
        cur.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + sql, params)
        plan = cur.fetchone()[0][0]
    nodes = sorted(set(_nodes(plan["Plan"])))
    return {
        "execution_ms": round(plan["Execution Time"], 2),
        "planning_ms": round(plan["Planning Time"], 2),
        "uses_gist_index": any("physicallocation_coordinates" in n for n in nodes),
        "node_types": nodes,
    }


def _nodes(node: dict):
    yield node["Node Type"] + (f" [{node['Index Name']}]" if "Index Name" in node else "")
    for child in node.get("Plans", []):
        yield from _nodes(child)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--iterations", type=int, default=50)
    ap.add_argument("--output", default="var/benchmarks/routing_geospatial.json")
    a = ap.parse_args()

    recorded = load_recorded()
    if not recorded:
        raise SystemExit("No recorded Phase 0 routes under data/processed/geoapify/routes/")
    client = recorded_client(recorded, cache=cache)
    to_albers = Transformer.from_crs("EPSG:4326", "EPSG:5070", always_xy=True)
    results = {
        "environment": {
            "python": platform.python_version(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "postgis": run_sql("SELECT PostGIS_Lib_Version()", {})[0][0],
            "physical_locations": PhysicalLocation.objects.count(),
            "iterations": a.iterations,
            "warmup": 3,
            "corridor_m": CORRIDOR_M,
        },
        "routes": {},
    }
    for name, payload in recorded.items():
        start, finish = endpoints(payload)
        body = {k: v for k, v in payload.items() if k != "_phase0"}
        key = cache_key("route", {**recorded_params(payload)})

        norm_ms, (geometry, meta) = timed(lambda b=body: normalize_route(b), a.iterations)

        def cold_fixture_route(s=start, f=finish, k=key):
            cache.delete(k)
            return client.route(s, f, CallBudget(), CallStats())

        cold_ms, route = timed(cold_fixture_route, min(a.iterations, 20))
        set_ms, _ = timed(lambda k=key, r=route: cache.set(k, r, 3600), a.iterations)
        get_ms, cached = timed(lambda k=key: cache.get(k), a.iterations)
        assert cached is not None

        sql, params = corridor_sql(), corridor_query_params(route.geometry, CORRIDOR_M)
        db_ms, rows = timed(lambda s=sql, p=params: run_sql(s, p), a.iterations)
        with CaptureQueriesContext(connection) as ctx:
            cc = corridor_candidates(route, CORRIDOR_M)
        locs = {r[0]: (r[2], r[3]) for r in rows}
        lats = np.array([v[0] for v in locs.values()])
        lons = np.array([v[1] for v in locs.values()])
        chain_ms, occ = timed(
            lambda g=route.geometry, y=lats, x=lons: locate_points(g, y, x, CORRIDOR_M),
            a.iterations,
        )
        brute_ms, brute = timed(
            lambda g=route.geometry, y=lats, x=lons: brute_force_lateral(g, y, x),
            min(a.iterations, 10),
            1,
        )
        nearest = np.array([min(o.lateral_m for o in occs) for occs in occ])

        e2e_ms, e2e = [], None
        e2e_local = []
        for _ in range(a.iterations):
            res = build_route_corridor(
                {"lat": start.lat, "lon": start.lon},
                {"lat": finish.lat, "lon": finish.lon},
                client=client,
            )
            e2e_ms.append(res.timings_ms["total_ms"])
            e2e_local.append(res.timings_ms["local_processing_ms"])
            e2e = res

        single_sql, single_params = single_geography_query(route.geometry)
        single_ms, single_rows = timed(lambda s=single_sql, p=single_params: run_sql(s, p), 10, 1)
        chunk_compare = {}
        for chunk in (16, 64, 256, 1024):
            csql, cparams = chunk_query(route.geometry, chunk)
            ms, crows = timed(lambda s=csql, p=cparams: run_sql(s, p), 10, 1)
            chunk_compare[str(chunk)] = {"ms": pct(ms), "rows": len(crows)}

        wkb_full = shapely.to_wkb(
            shapely.multilinestrings([shapely.linestrings(p) for p in route.geometry.parts()])
        )
        pg = dict(
            run_sql(
                f"""SELECT id, ST_Distance(coordinates, ST_GeomFromWKB(%(route)s, 4326)::geography)
                    FROM {PhysicalLocation._meta.db_table} WHERE id = ANY(%(ids)s)""",
                {"route": wkb_full, "ids": list(locs)},
            )
        )
        pg_lateral = np.array([pg[i] for i in locs])

        line_x, line_y = to_albers.transform(route.geometry.lon, route.geometry.lat)
        albers_line = shapely.LineString(np.column_stack([line_x, line_y]))
        sx, sy = to_albers.transform(lons, lats)
        albers_chain = shapely.line_locate_point(albers_line, shapely.points(sx, sy))
        albers_chain *= route.distance_m / albers_line.length
        our_chain = np.array([occs[0].chainage_m for occs in occ])

        results["routes"][name] = {
            "vertices": route.geometry.vertex_count,
            "provider_distance_m": route.distance_m,
            "geodesic_distance_m": round(route.geometry.geodesic_total_m, 1),
            "reconciliation_ratio": round(route.geometry.reconciliation_ratio, 5),
            "calibration": route.geometry.calibration,
            "steps_used": route.geometry.steps_used,
            "max_segment_m": round(float(np.diff(route.geometry.vertex_chainage_m).max()), 1),
            "recorded_provider_latency_ms": payload["_phase0"]["latency_ms"],
            "normalize_ms": pct(norm_ms),
            "fixture_route_cold_ms": pct(cold_ms),
            "cache_set_ms": pct(set_ms),
            "cache_get_ms": pct(get_ms),
            "db_spatial_query_ms": pct(db_ms),
            "chainage_ms": pct(chain_ms),
            "brute_force_projection_ms": pct(brute_ms),
            "brute_force_max_abs_diff_m": round(float(np.abs(brute - nearest).max()), 6),
            "cache_hit_total_ms": pct(e2e_ms),
            "cache_hit_local_processing_ms": pct(e2e_local),
            "cache_hit_http_attempts": e2e.stats.http_attempts,
            "cache_hit_cache_hits": e2e.stats.cache_hits_by_api(),
            "db_queries_corridor_stage": len(ctx.captured_queries),
            "physical_locations": cc.physical_locations,
            "candidates": len(cc.candidates),
            "ambiguous_locations": cc.ambiguous_locations,
            "unresolved": len(cc.unresolved),
            "explain_chunked_64": explain(sql, params),
            "explain_single_geography": explain(single_sql, single_params),
            "single_geography_query_ms": pct(single_ms),
            "single_geography_rows": len(single_rows),
            "chunk_size_comparison": chunk_compare,
            "lateral_vs_postgis_max_abs_diff_m": round(
                float(np.abs(nearest - pg_lateral).max()), 3
            ),
            "chainage_vs_phase0_albers_max_abs_diff_m": round(
                float(np.abs(our_chain - albers_chain).max()), 1
            ),
            "chainage_order_matches_albers": bool(
                (
                    np.argsort(our_chain, kind="stable") == np.argsort(albers_chain, kind="stable")
                ).all()
            ),
        }
        cache.delete(key)
        print(
            name, json.dumps(results["routes"][name]["cache_hit_local_processing_ms"]), flush=True
        )

    Path(a.output).parent.mkdir(parents=True, exist_ok=True)
    Path(a.output).write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
