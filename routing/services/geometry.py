"""Route geometry normalization and station chainage (distance along the road route).

Units: degrees for WGS84 lon/lat inputs, meters for every distance. Segment lengths are WGS84
geodesics (pyproj/Karney) rescaled to the provider's reported step distances. Station projection
uses a local tangent plane centred on each station, scaled by the ellipsoid's radii of curvature
at that latitude, so no nationwide projection is involved.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import shapely
from pyproj import Geod

from routing.services.errors import MalformedProviderResponse

GEOD = Geod(ellps="WGS84")
WGS84_A = 6_378_137.0
WGS84_E2 = (1 / 298.257223563) * (2 - 1 / 298.257223563)

RECONCILE_WARN_RATIO = 0.01
RECONCILE_FAIL_RATIO = 0.10
STEP_SCALE_BOUNDS = (0.5, 2.0)
STEP_SCALE_MIN_LENGTH_M = 50.0
ENCOUNTER_MERGE_GAP_M = 250.0


@dataclass(frozen=True)
class RouteGeometry:
    """Concatenated leg geometry with provider-calibrated chainage at every vertex.

    Leg ``k`` occupies vertices ``leg_offsets[k]:leg_offsets[k+1]``. No segment joins the last
    vertex of one leg to the first vertex of the next, so a gap is never bridged by a straight line.
    """

    lon: np.ndarray
    lat: np.ndarray
    vertex_chainage_m: np.ndarray
    leg_offsets: tuple[int, ...]
    total_m: float
    geodesic_total_m: float
    calibration: str
    reconciliation_ratio: float
    steps_used: int
    steps_rejected: int

    @property
    def vertex_count(self) -> int:
        return int(self.lon.size)

    def segment_starts(self) -> np.ndarray:
        starts = [
            np.arange(a, b - 1)
            for a, b in zip(self.leg_offsets, self.leg_offsets[1:], strict=False)
        ]
        return np.concatenate(starts) if starts else np.empty(0, dtype=np.int64)

    def parts(self) -> list[np.ndarray]:
        xy = np.column_stack([self.lon, self.lat])
        return [xy[a:b] for a, b in zip(self.leg_offsets, self.leg_offsets[1:], strict=False)]


@dataclass(frozen=True)
class Occurrence:
    chainage_m: float
    lateral_m: float
    segment_index: int
    route_lon: float
    route_lat: float


@dataclass
class _Leg:
    coords: np.ndarray
    distance_m: float | None
    steps: list[dict] = field(default_factory=list)


def geodesic_segment_lengths(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    if lon.size < 2:
        return np.zeros(0)
    _, _, dist = GEOD.inv(lon[:-1], lat[:-1], lon[1:], lat[1:])
    return np.asarray(dist, dtype=float)


def _finite_number(value: object, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise MalformedProviderResponse(f"Provider route has an invalid {what}.")
    if value < 0:
        raise MalformedProviderResponse(f"Provider route has a negative {what}.")
    return float(value)


def _coords_array(part: object) -> np.ndarray:
    if not isinstance(part, list) or not part:
        raise MalformedProviderResponse("Provider route geometry has an empty line.")
    try:
        arr = np.asarray([p[:2] for p in part], dtype=float)
    except (TypeError, ValueError, IndexError) as exc:
        raise MalformedProviderResponse("Provider route geometry has invalid positions.") from exc
    if arr.ndim != 2 or arr.shape[1] != 2:
        raise MalformedProviderResponse("Provider route geometry has invalid positions.")
    if not np.isfinite(arr).all():
        raise MalformedProviderResponse("Provider route geometry has non-finite coordinates.")
    lon, lat = arr[:, 0], arr[:, 1]
    if (np.abs(lat) > 90).any() or (np.abs(lon) > 180).any():
        raise MalformedProviderResponse("Provider route geometry has out-of-range coordinates.")
    return arr


def _calibrate_leg(leg: _Leg, geo: np.ndarray) -> tuple[np.ndarray, int, int, float]:
    """Return calibrated segment lengths for one leg, steps used/rejected, step-covered length."""
    geo_total = float(geo.sum())
    target = leg.distance_m
    if target is None:
        return geo.copy(), 0, 0, 0.0
    if geo_total <= 0:
        if target > 1.0:
            raise MalformedProviderResponse("Provider leg has distance but no geometry length.")
        return np.zeros_like(geo), 0, 0, 0.0

    scale = np.full(geo.size, target / geo_total)
    used = rejected = 0
    covered = 0.0
    n_vertices = leg.coords.shape[0]
    for step in leg.steps:
        fi, ti, dist = step.get("from_index"), step.get("to_index"), step.get("distance")
        valid = (
            isinstance(fi, int)
            and isinstance(ti, int)
            and not isinstance(fi, bool)
            and 0 <= fi <= ti <= n_vertices - 1
            and isinstance(dist, int | float)
            and math.isfinite(dist)
            and dist >= 0
        )
        if not valid:
            rejected += 1
            continue
        if ti == fi:
            continue
        step_geo = float(geo[fi:ti].sum())
        if step_geo <= 0:
            continue
        ratio = dist / step_geo
        lo, hi = STEP_SCALE_BOUNDS
        if step_geo >= STEP_SCALE_MIN_LENGTH_M and not lo <= ratio <= hi:
            rejected += 1
            continue
        scale[fi:ti] = ratio
        used += 1
        covered += step_geo
    calibrated = geo * scale
    cal_total = float(calibrated.sum())
    if cal_total > 0:
        calibrated *= target / cal_total
    return calibrated, used, rejected, covered


def normalize_route(payload: object) -> tuple[RouteGeometry, dict]:
    """Validate a Geoapify GeoJSON routing response and build calibrated geometry.

    Returns the geometry and a dict of provider properties (distance, time, mode, legs summary).
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("features"), list):
        raise MalformedProviderResponse("Provider route response has no features.")
    if not payload["features"]:
        raise MalformedProviderResponse("Provider route response has no features.")
    feature = payload["features"][0]
    if not isinstance(feature, dict):
        raise MalformedProviderResponse("Provider route feature is invalid.")
    geometry = feature.get("geometry") or {}
    props = feature.get("properties") or {}
    gtype = geometry.get("type")
    if gtype == "LineString":
        raw_parts = [geometry.get("coordinates")]
    elif gtype == "MultiLineString":
        raw_parts = geometry.get("coordinates")
        if not isinstance(raw_parts, list) or not raw_parts:
            raise MalformedProviderResponse("Provider route geometry is empty.")
    else:
        raise MalformedProviderResponse("Provider route geometry must be a (Multi)LineString.")
    units = props.get("distance_units", "meters")
    if units != "meters":
        raise MalformedProviderResponse("Provider route distance units are not meters.")

    total_m = _finite_number(props.get("distance"), "distance")
    time_s = _finite_number(props.get("time"), "time")
    coords = [_coords_array(p) for p in raw_parts]

    legs_raw = props.get("legs")
    legs_usable = isinstance(legs_raw, list) and len(legs_raw) == len(coords)
    legs: list[_Leg] = []
    for i, arr in enumerate(coords):
        if legs_usable and isinstance(legs_raw[i], dict):
            leg_d = _finite_number(legs_raw[i].get("distance"), "leg distance")
            steps = legs_raw[i].get("steps")
            legs.append(_Leg(arr, leg_d, steps if isinstance(steps, list) else []))
        else:
            legs_usable = False
            legs.append(_Leg(arr, None))
    if legs_usable:
        leg_sum = sum(leg.distance_m or 0.0 for leg in legs)
        if abs(leg_sum - total_m) > max(2.0, 1e-4 * total_m):
            raise MalformedProviderResponse("Provider leg distances do not sum to route distance.")

    geo_parts = [geodesic_segment_lengths(leg.coords[:, 0], leg.coords[:, 1]) for leg in legs]
    geodesic_total = float(sum(g.sum() for g in geo_parts))
    if geodesic_total > 0:
        ratio = total_m / geodesic_total
        if abs(ratio - 1.0) > RECONCILE_FAIL_RATIO:
            raise MalformedProviderResponse(
                "Provider route geometry length is inconsistent with the reported distance."
            )
    elif total_m > 1.0:
        raise MalformedProviderResponse("Provider route has distance but no geometry length.")
    else:
        ratio = 1.0

    calibrated_parts: list[np.ndarray] = []
    used = rejected = 0
    covered = 0.0
    for leg, geo in zip(legs, geo_parts, strict=False):
        cal, u, r, c = _calibrate_leg(leg, geo)
        calibrated_parts.append(cal)
        used, rejected, covered = used + u, rejected + r, covered + c
    if not legs_usable:
        cal_total = float(sum(c.sum() for c in calibrated_parts))
        factor = total_m / cal_total if cal_total > 0 else 0.0
        calibrated_parts = [c * factor for c in calibrated_parts]
        calibration = "provider_total"
    elif geodesic_total > 0 and covered >= 0.99 * geodesic_total:
        calibration = "provider_steps"
    else:
        calibration = "provider_legs"

    chain_parts = []
    offset = 0.0
    for cal in calibrated_parts:
        chain_parts.append(offset + np.concatenate([[0.0], np.cumsum(cal)]))
        offset += float(cal.sum())
    lon = np.concatenate([leg.coords[:, 0] for leg in legs])
    lat = np.concatenate([leg.coords[:, 1] for leg in legs])
    leg_offsets = tuple(int(x) for x in np.cumsum([0] + [leg.coords.shape[0] for leg in legs]))

    route = RouteGeometry(
        lon=lon,
        lat=lat,
        vertex_chainage_m=np.concatenate(chain_parts),
        leg_offsets=leg_offsets,
        total_m=total_m,
        geodesic_total_m=geodesic_total,
        calibration=calibration,
        reconciliation_ratio=ratio,
        steps_used=used,
        steps_rejected=rejected,
    )
    meta = {
        "distance_m": total_m,
        "duration_s": time_s,
        "mode": props.get("mode"),
        "legs": [
            {"distance_m": leg.distance_m, "vertices": int(leg.coords.shape[0])} for leg in legs
        ],
        "reconciliation_warning": abs(ratio - 1.0) > RECONCILE_WARN_RATIO,
    }
    return route, meta


def radii_of_curvature(lat_deg: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Meridional (M) and prime-vertical (N) radii of the WGS84 ellipsoid, meters."""
    s = np.sin(np.radians(lat_deg))
    w = 1.0 - WGS84_E2 * s * s
    return WGS84_A * (1 - WGS84_E2) / w**1.5, WGS84_A / np.sqrt(w)


def locate_points(
    route: RouteGeometry,
    lats: np.ndarray,
    lons: np.ndarray,
    corridor_m: float,
    *,
    tolerance_m: float | None = None,
    merge_gap_m: float = ENCOUNTER_MERGE_GAP_M,
) -> list[list[Occurrence]]:
    """Project points onto the route; return every distinct route encounter per point.

    An encounter is a maximal run of consecutive route segments within ``corridor_m`` (plus a small
    numerical tolerance) of the point. Runs separated by less than ``merge_gap_m`` of route are
    one encounter. Each encounter reports its nearest projection. Points farther than the
    corridor from every segment get an empty list.
    """
    lats = np.asarray(lats, dtype=float)
    lons = np.asarray(lons, dtype=float)
    out: list[list[Occurrence]] = [[] for _ in range(lats.size)]
    seg = route.segment_starts()
    if lats.size == 0 or seg.size == 0:
        return out
    if tolerance_m is None:
        tolerance_m = max(5.0, 0.002 * corridor_m)
    radius = corridor_m + tolerance_m

    ax, ay = route.lon[seg], route.lat[seg]
    bx, by = route.lon[seg + 1], route.lat[seg + 1]
    lines = shapely.linestrings(
        np.stack([np.column_stack([ax, ay]), np.column_stack([bx, by])], axis=1)
    )
    tree = shapely.STRtree(lines)

    m_rad, n_rad = radii_of_curvature(lats)
    cos_lat = np.cos(np.radians(lats))
    dlat = np.degrees(radius / m_rad)
    dlon = np.degrees(radius / (n_rad * np.maximum(cos_lat, 1e-6)))
    boxes = shapely.box(lons - dlon, lats - dlat, lons + dlon, lats + dlat)
    pt_idx, seg_idx = tree.query(boxes)
    if pt_idx.size == 0:
        return out

    kx = n_rad[pt_idx] * cos_lat[pt_idx] * (np.pi / 180.0)
    ky = m_rad[pt_idx] * (np.pi / 180.0)
    px, py = lons[pt_idx], lats[pt_idx]
    x1, y1 = (ax[seg_idx] - px) * kx, (ay[seg_idx] - py) * ky
    x2, y2 = (bx[seg_idx] - px) * kx, (by[seg_idx] - py) * ky
    dx, dy = x2 - x1, y2 - y1
    len2 = dx * dx + dy * dy
    with np.errstate(invalid="ignore", divide="ignore"):
        t = np.where(len2 > 0, -(x1 * dx + y1 * dy) / len2, 0.0)
    t = np.clip(t, 0.0, 1.0)
    cx, cy = x1 + t * dx, y1 + t * dy
    lateral = np.hypot(cx, cy)

    start_chain = route.vertex_chainage_m[seg[seg_idx]]
    end_chain = route.vertex_chainage_m[seg[seg_idx] + 1]
    chain = start_chain + t * (end_chain - start_chain)
    proj_lon = px + cx / kx
    proj_lat = py + cy / ky

    keep = lateral <= radius
    order = np.lexsort((seg_idx[keep], pt_idx[keep]))
    k_pt = pt_idx[keep][order]
    k_seg = seg_idx[keep][order]
    k_lat = lateral[keep][order]
    k_chain = chain[keep][order]
    k_start = start_chain[keep][order]
    k_end = end_chain[keep][order]
    k_plon = proj_lon[keep][order]
    k_plat = proj_lat[keep][order]

    boundaries = np.flatnonzero(np.diff(k_pt)) + 1
    for lo, hi in zip(np.r_[0, boundaries], np.r_[boundaries, k_pt.size], strict=False):
        if lo == hi:
            continue
        encounters: list[tuple[int, int]] = []
        run_lo = lo
        for i in range(lo + 1, hi + 1):
            if i == hi or (
                k_seg[i] != k_seg[i - 1] + 1 and k_start[i] - k_end[i - 1] > merge_gap_m
            ):
                encounters.append((run_lo, i))
                run_lo = i
        point = int(k_pt[lo])
        for a, b in encounters:
            j = a + int(np.argmin(k_lat[a:b]))
            out[point].append(
                Occurrence(
                    chainage_m=float(k_chain[j]),
                    lateral_m=float(k_lat[j]),
                    segment_index=int(k_seg[j]),
                    route_lon=float(k_plon[j]),
                    route_lat=float(k_plat[j]),
                )
            )
    return out


def chunked_multilinestring(route: RouteGeometry, max_vertices: int = 64) -> shapely.Geometry:
    """Split each leg into short overlapping lines so a spatial index can prune per chunk."""
    lines = []
    step = max_vertices - 1
    for part in route.parts():
        if part.shape[0] == 1:
            part = np.vstack([part, part])
        for start in range(0, part.shape[0] - 1, step):
            lines.append(part[start : start + max_vertices])
    return shapely.multilinestrings([shapely.linestrings(chunk) for chunk in lines])
