"""PostGIS candidate retrieval: eligible fuel stations within a corridor around the route."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

import shapely
from django.db import connection

from routing.services.geometry import RouteGeometry, chunked_multilinestring
from stations.models import FuelStation, PhysicalLocation, StationLocationProvenance

CHUNK_VERTICES = 64


@dataclass(frozen=True)
class CorridorStation:
    physical_location_id: int
    physical_location_key: str
    lat: float
    lon: float
    colocated_count: int
    opis_id: str
    name: str
    address: str
    city: str
    state: str
    median_price: Decimal
    min_price: Decimal
    max_price: Decimal
    price_observation_count: int
    distinct_price_count: int
    price_ambiguous: bool
    colocated_rank: int | None
    location_source: str
    location_source_ref: str
    match_method: str
    matcher_version: str


def _sql() -> str:
    pl = PhysicalLocation._meta.db_table
    fs = FuelStation._meta.db_table
    prov = StationLocationProvenance._meta.db_table
    return f"""
    WITH chunks AS (
        SELECT (ST_Dump(ST_GeomFromWKB(%(route)s, 4326))).geom::geography AS g
    ),
    hits AS (
        SELECT DISTINCT pl.id
        FROM chunks
        JOIN {pl} pl ON ST_DWithin(pl.coordinates, chunks.g, %(radius)s)
    )
    SELECT pl.id, pl.location_key, ST_Y(pl.coordinates::geometry), ST_X(pl.coordinates::geometry),
           pl.member_count, fs.opis_id, fs.name, fs.address, fs.city, fs.state,
           fs.median_price, fs.min_price, fs.max_price, fs.price_observation_count,
           fs.distinct_price_count, fs.price_ambiguous, fs.colocated_rank,
           p.source, p.source_ref, p.method, p.matcher_version
    FROM hits
    JOIN {pl} pl ON pl.id = hits.id
    JOIN {fs} fs ON fs.physical_location_id = pl.id
    JOIN {prov} p ON p.station_id = fs.opis_id
    WHERE fs.optimization_eligible
      AND fs.median_price IS NOT NULL
      AND p.status = %(accepted)s
    ORDER BY pl.id, fs.colocated_rank, fs.opis_id
    """


def corridor_query_params(route: RouteGeometry, corridor_m: float) -> dict:
    wkb = shapely.to_wkb(chunked_multilinestring(route, CHUNK_VERTICES))
    return {
        "route": wkb,
        "radius": float(corridor_m),
        "accepted": StationLocationProvenance.MatchStatus.ACCEPTED.value,
    }


def corridor_sql() -> str:
    return _sql()


def find_corridor_stations(route: RouteGeometry, corridor_m: float) -> list[CorridorStation]:
    """One query: geography ST_DWithin (meters, spheroid) against GiST-indexed locations.

    Returns every eligible station (accepted coordinates, CSV-derived median price); no truncation.
    """
    with connection.cursor() as cur:
        cur.execute(_sql(), corridor_query_params(route, corridor_m))
        rows = cur.fetchall()
    return [CorridorStation(*row) for row in rows]
