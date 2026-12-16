"""Phase 0 spike: live Geoapify route checks and accepted-station coverage along each route.

Raw route responses are cached; an existing cache file is never re-requested.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import LineString, Point

sys.path.insert(0, os.path.dirname(__file__))
import phase0_enrichment as m  # noqa: E402

ENDPOINT = "https://api.geoapify.com/v1/routing"
METERS_PER_MILE = 1609.344
RANGE_MILES = 500.0
CORRIDORS_MILES = (1.0, 2.0, 5.0)
TRIPS = {
    "dallas_austin": (("TX", "DALLAS"), ("TX", "AUSTIN")),
    "chicago_dallas": (("IL", "CHICAGO"), ("TX", "DALLAS")),
    "newyork_losangeles": (("NY", "NEW YORK"), ("CA", "LOS ANGELES")),
    "kansascity_saltlakecity": (("MO", "KANSAS CITY"), ("UT", "SALT LAKE CITY")),
}
TO_ALBERS = Transformer.from_crs("EPSG:4326", "EPSG:5070", always_xy=True)


def fetch(name: str, start: tuple[float, float], end: tuple[float, float], out_dir: str) -> dict:
    path = os.path.join(out_dir, f"{name}.json")
    if os.path.exists(path):
        return json.load(open(path, encoding="utf-8"))
    from phase0_geoapify import Client, route_credits

    client = Client()
    est_m = m.haversine_km(*start, *end) * 1000 * 1.35
    est = route_credits(2, est_m)
    params = {"waypoints": f"{start[0]},{start[1]}|{end[0]},{end[1]}", "mode": "truck", "format": "geojson"}
    resp = client.request("GET", ENDPOINT, "route", est, params=params, use_reserve=True, note=name)
    if resp is None or resp.status_code != 200:
        raise SystemExit(f"{name}: routing failed with {getattr(resp, 'status_code', 'transport error')}")
    data = resp.json()
    dist = data["features"][0]["properties"]["distance"]
    actual = route_credits(2, dist)
    if actual != est:
        client.adjust("route", actual - est, f"{name}: distance {dist} m")
    led = [json.loads(x) for x in open(client.ledger, encoding="utf-8")]
    data["_phase0"] = {"latency_ms": [e for e in led if e["note"] == name and e["status"] == 200][-1]["latency_ms"],
                       "credits": actual, "params": params}
    os.makedirs(out_dir, exist_ok=True)
    json.dump(data, open(path, "w", encoding="utf-8"))
    return data


def route_line(data: dict) -> tuple[LineString, dict]:
    feat = data["features"][0]
    g = feat["geometry"]
    parts = g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]
    coords: list[list[float]] = []
    for part in parts:
        coords.extend(part if not coords or part[0] != coords[-1] else part[1:])
    xs, ys = TO_ALBERS.transform([c[0] for c in coords], [c[1] for c in coords])
    return LineString(zip(xs, ys)), {"lonlat": coords, "props": feat["properties"], "parts": len(parts)}


def load_usable_stations(path: str) -> pd.DataFrame:
    d = pd.read_csv(path, dtype=str)
    d = d[d.status == "accepted"].copy()
    d["lat"], d["lon"] = d.lat.astype(float), d.lon.astype(float)
    d = d.drop_duplicates(["source", "source_ref"])
    d["x"], d["y"] = TO_ALBERS.transform(d.lon.values, d.lat.values)
    return d


def analyse(name: str, data: dict, stations: pd.DataFrame, v: m.Validator) -> dict:
    line, meta = route_line(data)
    props = meta["props"]
    provider_m = float(props["distance"])
    scale = provider_m / line.length
    legs = props.get("legs") or []
    lonlat = meta["lonlat"]
    outside = sum(1 for lon, lat in lonlat[:: max(1, len(lonlat) // 400)]
                  if not any(p.contains(Point(lon, lat)) for p in v.states.values()))
    pts = shapely.points(stations.x.values, stations.y.values)
    lateral_m = shapely.distance(line, pts) * scale
    chain_m = shapely.line_locate_point(line, pts) * scale
    result = {
        "route": name, "mode": props.get("mode"), "provider_distance_mi": round(provider_m / METERS_PER_MILE, 1),
        "provider_time_h": round(float(props["time"]) / 3600, 2), "legs": len(legs),
        "leg_distance_sum_mi": round(sum(float(l["distance"]) for l in legs) / METERS_PER_MILE, 1),
        "geometry_parts": meta["parts"], "vertices": len(lonlat),
        "albers_to_provider_scale": round(scale, 4),
        "sampled_vertices_outside_us_states": outside,
        "latency_ms": data.get("_phase0", {}).get("latency_ms"), "credits": data.get("_phase0", {}).get("credits"),
        "corridors": {},
    }
    total_mi = provider_m / METERS_PER_MILE
    for w in CORRIDORS_MILES:
        mask = lateral_m <= w * METERS_PER_MILE
        ch = np.sort(chain_m[mask] / METERS_PER_MILE)
        stops = np.concatenate([[0.0], ch, [total_mi]])
        gaps = np.diff(stops)
        i = int(np.argmax(gaps))
        result["corridors"][f"{w:g}mi"] = {
            "stations": int(mask.sum()),
            "stations_per_100mi": round(mask.sum() / total_mi * 100, 2),
            "largest_gap_mi": round(float(gaps[i]), 1),
            "largest_gap_from_to_mi": [round(float(stops[i]), 1), round(float(stops[i + 1]), 1)],
            "feasible_500mi_full_start_zero_reserve": bool(gaps.max() <= RANGE_MILES),
            "min_stops_needed": min_stops(ch, total_mi),
        }
    return result


def min_stops(chainages: np.ndarray, total: float) -> int | None:
    pos, reach, stops, i = 0.0, RANGE_MILES, 0, 0
    while reach < total:
        best = None
        while i < len(chainages) and chainages[i] <= reach:
            best = chainages[i]
            i += 1
        if best is None or best <= pos:
            return None
        pos, reach, stops = best, best + RANGE_MILES, stops + 1
    return stops


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stations", default="data/processed/atp-match-full.csv")
    ap.add_argument("--census-dir", default="data/processed/census")
    ap.add_argument("--out-dir", default="data/processed/geoapify/routes")
    ap.add_argument("--trips", nargs="*", default=list(TRIPS))
    ap.add_argument("--execute", action="store_true", help="allow live requests for uncached routes")
    a = ap.parse_args()
    v = m.Validator(a.census_dir)
    stations = load_usable_stations(a.stations)
    os.makedirs(a.out_dir, exist_ok=True)
    results = []
    for name in a.trips:
        (s_st, s_city), (e_st, e_city) = TRIPS[name]
        start, end = v.places[(s_st, s_city)][0], v.places[(e_st, e_city)][0]
        cached = os.path.exists(os.path.join(a.out_dir, f"{name}.json"))
        if not cached and not a.execute:
            print(f"{name}: not cached; rerun with --execute to request")
            continue
        results.append(analyse(name, fetch(name, start, end, a.out_dir), stations, v))
    print(json.dumps(results, indent=1))
    with open(os.path.join(a.out_dir, "coverage_summary.json"), "w", encoding="utf-8") as fh:
        json.dump({"usable_stations": len(stations), "routes": results}, fh, indent=1)


if __name__ == "__main__":
    main()
