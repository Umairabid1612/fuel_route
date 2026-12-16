from decimal import Decimal

import pytest
from django.contrib.gis.geos import Point
from django.db import connection
from django.test.utils import CaptureQueriesContext

from routing.services.corridor import corridor_query_params, corridor_sql, find_corridor_stations
from routing.services.geometry import normalize_route
from stations.models import FuelStation, PhysicalLocation, StationLocationProvenance
from tests.routing_support import offset, route_payload, walk

MILE = 1609.344
START = (-100.0, 40.0)


def add_station(
    opis_id,
    lon,
    lat,
    *,
    price="3.50",
    status="accepted",
    eligible=True,
    location=None,
    rank=1,
    name=None,
):
    loc = location or PhysicalLocation.objects.create(
        location_key=f"pl_{opis_id}",
        coordinates=Point(lon, lat, srid=4326),
        representative_opis_id=opis_id,
    )
    st = FuelStation.objects.create(
        opis_id=opis_id,
        name=name or f"STATION #{opis_id}",
        address="I-80 EXIT 1",
        city="Town",
        state="NE",
        optimization_eligible=eligible,
        physical_location=loc,
        colocated_rank=rank,
        median_price=Decimal(price) if price is not None else None,
        min_price=Decimal(price) if price is not None else None,
        max_price=Decimal(price) if price is not None else None,
        price_observation_count=1,
        distinct_price_count=1,
    )
    StationLocationProvenance.objects.create(
        station=st,
        status=status,
        method="brand_store_number_city",
        source="atp:test:x",
        source_ref=opis_id,
        latitude=Decimal(f"{lat:.6f}"),
        longitude=Decimal(f"{lon:.6f}"),
        matcher_version="test-0.1",
    )
    return loc


@pytest.fixture
def north_route():
    leg = walk(START, [(0, 50_000)], spacing_m=200)
    route, _ = normalize_route(route_payload([leg]))
    return route, leg


@pytest.mark.django_db
def test_corridor_boundary_inclusion(north_route):
    route, leg = north_route
    mid = leg[125]
    add_station("in_1600", *offset(*mid, 90, 1_600))
    add_station("out_1620", *offset(*mid, 90, 1_620))
    add_station("in_west", *offset(*mid, 270, 1_000))
    add_station("in_exact", *offset(*leg[50], 90, 1_609.0))
    add_station("out_exact", *offset(*leg[200], 90, 1_610.0))
    ids = {s.opis_id for s in find_corridor_stations(route, MILE)}
    assert ids == {"in_1600", "in_west", "in_exact"}


@pytest.mark.django_db
def test_corridor_beyond_route_ends_uses_distance_not_projection(north_route):
    route, leg = north_route
    add_station("before_start", *offset(*START, 180, 1_500))
    add_station("far_before_start", *offset(*START, 180, 1_700))
    ids = {s.opis_id for s in find_corridor_stations(route, MILE)}
    assert ids == {"before_start"}


@pytest.mark.django_db
def test_only_accepted_priced_eligible_stations(north_route):
    route, leg = north_route
    p = offset(*leg[100], 90, 300)
    add_station("ok", *p)
    add_station("probable", *p, status="probable")
    add_station("no_price", *p, price=None)
    add_station("not_eligible", *p, eligible=False)
    rows = find_corridor_stations(route, MILE)
    assert [r.opis_id for r in rows] == ["ok"]
    r = rows[0]
    assert r.median_price == Decimal("3.50")
    assert r.location_source == "atp:test:x" and r.matcher_version == "test-0.1"


@pytest.mark.django_db
def test_colocated_stations_returned_in_rank_order(north_route):
    route, leg = north_route
    loc = add_station("b_second", *offset(*leg[60], 90, 200), price="3.40", rank=2)
    add_station("a_first", 0, 0, price="3.30", location=loc, rank=1)
    loc.member_count = 2
    loc.save()
    rows = find_corridor_stations(route, MILE)
    assert [r.opis_id for r in rows] == ["a_first", "b_second"]
    assert {r.physical_location_id for r in rows} == {loc.id}
    assert all(r.colocated_count == 2 for r in rows)


@pytest.mark.django_db
def test_empty_result_is_one_query(north_route):
    route, _ = north_route
    add_station("far", *offset(*START, 90, 30_000))
    with CaptureQueriesContext(connection) as ctx:
        rows = find_corridor_stations(route, MILE)
    assert rows == []
    assert len(ctx.captured_queries) == 1


@pytest.mark.django_db
def test_candidate_query_is_single_query_for_many_stations(north_route):
    route, leg = north_route
    for i in range(30):
        add_station(f"s{i:02d}", *offset(*leg[i * 8], 90 if i % 2 else 270, 100 + i * 10))
    with CaptureQueriesContext(connection) as ctx:
        rows = find_corridor_stations(route, MILE)
    assert len(rows) == 30
    assert len(ctx.captured_queries) == 1


@pytest.mark.django_db
def test_corridor_query_can_use_gist_index(north_route):
    route, _ = north_route
    with connection.cursor() as cur:
        cur.execute("SET LOCAL enable_seqscan = off")
        cur.execute("EXPLAIN " + corridor_sql(), corridor_query_params(route, MILE))
        plan = "\n".join(row[0] for row in cur.fetchall())
    assert "physicallocation_coordinates" in plan
