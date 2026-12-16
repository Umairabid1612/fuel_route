"""Phase 2 trip pipeline: endpoints, provider road route, corridor candidates with chainage."""

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache

import httpx
import numpy as np
from django.conf import settings
from django.core.cache import cache as django_cache
from django.db import connection

from routing.services.corridor import CorridorStation, find_corridor_stations
from routing.services.errors import InvalidParameter
from routing.services.geoapify import (
    CallBudget,
    CallStats,
    GeoapifyClient,
    ProviderRoute,
    ResolvedEndpoint,
)
from routing.services.geometry import Occurrence, locate_points
from routing.services.locations import LatLon, parse_location

METERS_PER_MILE = 1609.344
DETOUR_METHOD = "2x_lateral_offset_straight_line_lower_bound"


@dataclass(frozen=True)
class CandidateStation:
    opis_id: str
    name: str
    address: str
    city: str
    state: str
    lat: float
    lon: float
    physical_location_id: int
    physical_location_key: str
    colocated_rank: int | None
    colocated_count: int
    median_price: Decimal
    min_price: Decimal
    max_price: Decimal
    price_observation_count: int
    distinct_price_count: int
    price_ambiguous: bool
    chainage_m: float
    lateral_m: float
    estimated_detour_m: float
    occurrences: tuple[Occurrence, ...]
    projection_ambiguous: bool
    location_source: str
    location_source_ref: str
    match_method: str
    matcher_version: str
    detour_method: str = DETOUR_METHOD
    detour_verified: bool = False
    access_verified: bool = False


@dataclass
class CorridorCandidates:
    corridor_m: float
    candidates: list[CandidateStation]
    unresolved: list[str]
    physical_locations: int
    ambiguous_locations: int
    db_queries: int
    db_ms: float
    chainage_ms: float


@dataclass
class RouteCorridorResult:
    start: ResolvedEndpoint
    finish: ResolvedEndpoint
    route: ProviderRoute
    corridor: CorridorCandidates
    stats: CallStats
    timings_ms: dict[str, float] = field(default_factory=dict)


class _QueryCounter:
    def __init__(self) -> None:
        self.count = 0

    def __call__(self, execute, sql, params, many, context):
        self.count += 1
        return execute(sql, params, many, context)


def validate_corridor(corridor_m: float | None) -> float:
    cfg = settings.ROUTING
    if corridor_m is None:
        return float(cfg["CORRIDOR_DEFAULT_M"])
    if isinstance(corridor_m, bool) or not isinstance(corridor_m, int | float):
        raise InvalidParameter("corridor must be a number of meters.")
    value = float(corridor_m)
    if not cfg["CORRIDOR_MIN_M"] <= value <= cfg["CORRIDOR_MAX_M"]:
        raise InvalidParameter(
            f"corridor must be between {cfg['CORRIDOR_MIN_M']} and {cfg['CORRIDOR_MAX_M']} meters."
        )
    return value


def corridor_candidates(route: ProviderRoute, corridor_m: float) -> CorridorCandidates:
    """PostGIS corridor retrieval followed by per-location chainage projection."""
    counter = _QueryCounter()
    t0 = time.perf_counter()
    with connection.execute_wrapper(counter):
        rows = find_corridor_stations(route.geometry, corridor_m)
    t1 = time.perf_counter()

    by_location: dict[int, list[CorridorStation]] = defaultdict(list)
    for row in rows:
        by_location[row.physical_location_id].append(row)
    loc_ids = list(by_location)
    lats = np.array([by_location[i][0].lat for i in loc_ids])
    lons = np.array([by_location[i][0].lon for i in loc_ids])
    occurrences = locate_points(route.geometry, lats, lons, corridor_m)

    candidates: list[CandidateStation] = []
    unresolved: list[str] = []
    ambiguous = 0
    for loc_id, occ in zip(loc_ids, occurrences, strict=False):
        members = by_location[loc_id]
        if not occ:
            unresolved.extend(m.opis_id for m in members)
            continue
        ambiguous += len(occ) > 1
        first = occ[0]
        for m in members:
            candidates.append(
                CandidateStation(
                    opis_id=m.opis_id,
                    name=m.name,
                    address=m.address,
                    city=m.city,
                    state=m.state,
                    lat=m.lat,
                    lon=m.lon,
                    physical_location_id=loc_id,
                    physical_location_key=m.physical_location_key,
                    colocated_rank=m.colocated_rank,
                    colocated_count=m.colocated_count,
                    median_price=m.median_price,
                    min_price=m.min_price,
                    max_price=m.max_price,
                    price_observation_count=m.price_observation_count,
                    distinct_price_count=m.distinct_price_count,
                    price_ambiguous=m.price_ambiguous,
                    chainage_m=first.chainage_m,
                    lateral_m=first.lateral_m,
                    estimated_detour_m=2.0 * first.lateral_m,
                    occurrences=tuple(occ),
                    projection_ambiguous=len(occ) > 1,
                    location_source=m.location_source,
                    location_source_ref=m.location_source_ref,
                    match_method=m.match_method,
                    matcher_version=m.matcher_version,
                )
            )
    candidates.sort(key=lambda c: (c.chainage_m, c.colocated_rank or 0, c.opis_id))
    t2 = time.perf_counter()
    return CorridorCandidates(
        corridor_m=corridor_m,
        candidates=candidates,
        unresolved=sorted(unresolved),
        physical_locations=len(loc_ids),
        ambiguous_locations=ambiguous,
        db_queries=counter.count,
        db_ms=(t1 - t0) * 1000,
        chainage_ms=(t2 - t1) * 1000,
    )


def _resolve(value: str | LatLon, client: GeoapifyClient, budget: CallBudget, stats: CallStats):
    if isinstance(value, LatLon):
        return ResolvedEndpoint(lat=value.lat, lon=value.lon, source="input_coordinates")
    return client.geocode(value, budget, stats)


def build_route_corridor(
    start: object,
    finish: object,
    *,
    client: GeoapifyClient | None = None,
    corridor_m: float | None = None,
    budget: CallBudget | None = None,
    stats: CallStats | None = None,
) -> RouteCorridorResult:
    """Validate inputs, resolve endpoints (≤2 geocodes), fetch one route, select candidates."""
    t0 = time.perf_counter()
    start_in, finish_in = parse_location(start), parse_location(finish)
    corridor = validate_corridor(corridor_m)
    cfg = settings.ROUTING
    client = client or default_client()
    budget = budget or CallBudget(cfg["MAX_HTTP_ATTEMPTS"], cfg["TRIP_DEADLINE_S"])
    stats = stats if stats is not None else CallStats()

    start_ep = _resolve(start_in, client, budget, stats)
    finish_ep = _resolve(finish_in, client, budget, stats)
    route = client.route(
        LatLon(start_ep.lat, start_ep.lon), LatLon(finish_ep.lat, finish_ep.lon), budget, stats
    )
    t1 = time.perf_counter()
    corridor_result = corridor_candidates(route, corridor)
    t2 = time.perf_counter()

    total = (t2 - t0) * 1000
    timings = {
        "provider_ms": round(stats.provider_ms, 2),
        "cache_ms": round(stats.cache_ms, 2),
        "resolve_and_route_ms": round((t1 - t0) * 1000, 2),
        "db_spatial_query_ms": round(corridor_result.db_ms, 2),
        "chainage_ms": round(corridor_result.chainage_ms, 2),
        "total_ms": round(total, 2),
        "local_processing_ms": round(total - stats.provider_ms, 2),
    }
    return RouteCorridorResult(start_ep, finish_ep, route, corridor_result, stats, timings)


@lru_cache(maxsize=1)
def _shared_http() -> httpx.Client:
    return httpx.Client(headers={"User-Agent": "fuelroute/0.1"})


def default_client() -> GeoapifyClient:
    cfg = settings.ROUTING
    return GeoapifyClient(
        settings.GEOAPIFY_API_KEY,
        http=_shared_http(),
        cache=django_cache,
        mode=cfg["PROVIDER_MODE"],
        connect_timeout_s=cfg["CONNECT_TIMEOUT_S"],
        geocode_timeout_s=cfg["GEOCODE_TIMEOUT_S"],
        route_timeout_s=cfg["ROUTE_TIMEOUT_S"],
        route_cache_ttl_s=cfg["ROUTE_CACHE_TTL_S"],
        geocode_cache_ttl_s=cfg["GEOCODE_CACHE_TTL_S"],
    )
