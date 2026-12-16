"""Deterministic synthetic route builders for routing tests (no provider data)."""

from __future__ import annotations

import pickle

from pyproj import Geod

GEOD = Geod(ellps="WGS84")


def coords(p: tuple[float, float]) -> dict[str, float]:
    return {"lat": p[1], "lon": p[0]}


def offset(lon: float, lat: float, azimuth_deg: float, dist_m: float) -> tuple[float, float]:
    lon2, lat2, _ = GEOD.fwd(lon, lat, azimuth_deg, dist_m)
    return float(lon2), float(lat2)


def geodesic_path(lon1, lat1, lon2, lat2, n_inner: int) -> list[tuple[float, float]]:
    inner = GEOD.npts(lon1, lat1, lon2, lat2, n_inner) if n_inner else []
    return [(lon1, lat1), *inner, (lon2, lat2)]


def walk(start: tuple[float, float], moves: list[tuple[float, float]], spacing_m: float = 100.0):
    """Polyline from ``start`` following (azimuth, distance) moves, a vertex every ``spacing_m``."""
    pts = [start]
    for az, dist in moves:
        n = max(1, round(dist / spacing_m))
        for _ in range(n):
            pts.append(offset(*pts[-1], az, dist / n))
    return pts


def path_length(points) -> float:
    lons = [p[0] for p in points]
    lats = [p[1] for p in points]
    return float(GEOD.line_length(lons, lats)) if len(points) > 1 else 0.0


def route_payload(
    legs,
    *,
    geometry_type: str = "MultiLineString",
    steps=None,
    scale: float = 1.0,
    time_s: float = 3600.0,
) -> dict:
    """Geoapify-shaped GeoJSON route; one step per leg unless ``steps`` (per-leg lists) is given."""
    leg_props = []
    for i, leg in enumerate(legs):
        dist = path_length(leg) * scale
        leg_steps = (
            steps[i]
            if steps is not None
            else [{"from_index": 0, "to_index": len(leg) - 1, "distance": dist, "time": time_s}]
        )
        leg_props.append({"distance": dist, "time": time_s, "steps": leg_steps})
    coords = [[list(p) for p in leg] for leg in legs]
    if geometry_type == "LineString":
        assert len(legs) == 1
        geometry = {"type": "LineString", "coordinates": coords[0]}
    else:
        geometry = {"type": "MultiLineString", "coordinates": coords}
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "mode": "truck",
                    "distance": sum(lp["distance"] for lp in leg_props),
                    "distance_units": "meters",
                    "time": time_s * len(legs),
                    "legs": leg_props,
                },
                "geometry": geometry,
            }
        ],
    }


class PickleCache:
    """Minimal cache that pickles values like Django's database cache does."""

    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}

    def get(self, key, default=None):
        raw = self.data.get(key)
        return default if raw is None else pickle.loads(raw)

    def set(self, key, value, timeout=None) -> None:
        self.data[key] = pickle.dumps(value)
