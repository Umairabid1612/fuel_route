from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from decimal import Decimal

EARTH_RADIUS_M = 6_371_000.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


@dataclass(frozen=True)
class StationGeo:
    opis_id: str
    name: str
    lat: float
    lon: float
    source: str
    source_ref: str
    shares_source_feature: bool


def initial_location_key(st: StationGeo) -> str:
    if st.source and st.source_ref:
        return f"src:{st.source}:{st.source_ref}"
    return f"solo:{st.opis_id}"


def assign_physical_location_keys(stations: list[StationGeo]) -> dict[str, str]:
    """Map opis_id → stable physical_location_key.

    Only stations matched to the same enrichment source feature (source + source_ref) share a
    physical location; they carry identical coordinates. Proximity alone never merges stations:
    distinct store numbers 100 m apart, or opposite carriageways, stay separate candidates.
    Keys are deterministic SHA-256 prefixes of the sorted member opis_ids.
    """
    components: dict[str, list[str]] = {}
    for st in stations:
        components.setdefault(initial_location_key(st), []).append(st.opis_id)

    out: dict[str, str] = {}
    for members in components.values():
        members_sorted = sorted(members)
        digest = hashlib.sha256(",".join(members_sorted).encode()).hexdigest()[:32]
        pl_key = f"pl_{digest}"
        for oid in members_sorted:
            out[oid] = pl_key
    return out


def colocated_selection_order(
    opis_ids: list[str],
    median_by_id: dict[str, Decimal],
) -> list[str]:
    """Deterministic ordering when multiple OPIS IDs share a physical stop."""
    return sorted(opis_ids, key=lambda oid: (median_by_id.get(oid, Decimal("999")), oid))
