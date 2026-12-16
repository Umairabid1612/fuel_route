from decimal import Decimal

import httpx
import pytest
from django.core.cache import cache

from routing.services.errors import InvalidLocation, InvalidParameter
from routing.services.geoapify import GeoapifyClient
from routing.services.route_corridor import build_route_corridor
from tests.integration.test_corridor_query import add_station
from tests.routing_support import offset, route_payload, walk

ORIGIN = (-97.0, 33.0)
U_ROUTE = walk(ORIGIN, [(0, 50_000), (90, 10_000), (180, 50_000)], spacing_m=250)


def client_for(payload, calls):
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=payload)

    return GeoapifyClient(
        "k", http=httpx.Client(transport=httpx.MockTransport(handler)), cache=cache
    )


def coords(p):
    return {"lat": p[1], "lon": p[0]}


@pytest.fixture
def stations():
    top = offset(*U_ROUTE[220], 0, 300)
    late = offset(*U_ROUTE[432], 90, 400)
    add_station("late_but_near_origin", *late, price="3.10")
    add_station("top", *top, price="3.90")
    add_station("hairpin_free_far", *offset(*ORIGIN, 270, 20_000))
    return top, late


@pytest.mark.django_db
def test_pipeline_orders_by_road_distance_and_reports_metadata(stations):
    calls = []
    client = client_for(route_payload([U_ROUTE]), calls)
    start, finish = U_ROUTE[0], U_ROUTE[-1]
    result = build_route_corridor(coords(start), coords(finish), client=client)

    ids = [c.opis_id for c in result.corridor.candidates]
    assert ids == ["top", "late_but_near_origin"]
    top, late = result.corridor.candidates
    assert top.chainage_m == pytest.approx(50_000 + 5_000, abs=20)
    assert late.chainage_m == pytest.approx(110_000 - 2_000, abs=20)
    assert late.lateral_m == pytest.approx(400, abs=2)
    assert late.estimated_detour_m == pytest.approx(2 * late.lateral_m)
    assert late.detour_verified is False and late.access_verified is False
    assert late.median_price == Decimal("3.10")
    assert late.location_source == "atp:test:x"
    assert result.corridor.db_queries == 1
    assert result.corridor.unresolved == []
    assert result.stats.http_attempts == 1 and len(calls) == 1
    assert result.start.source == "input_coordinates"
    assert set(result.timings_ms) >= {
        "provider_ms",
        "cache_ms",
        "db_spatial_query_ms",
        "chainage_ms",
        "total_ms",
        "local_processing_ms",
    }

    again = build_route_corridor(coords(start), coords(finish), client=client)
    assert again.stats.http_attempts == 0
    assert again.stats.cache_hits_by_api() == {"route": 1}
    assert [c.opis_id for c in again.corridor.candidates] == ids
    assert len(calls) == 1


@pytest.mark.django_db
def test_pipeline_empty_corridor():
    calls = []
    leg = walk((-110.0, 45.0), [(90, 20_000)])
    result = build_route_corridor(
        coords(leg[0]), coords(leg[-1]), client=client_for(route_payload([leg]), calls)
    )
    assert result.corridor.candidates == []
    assert result.corridor.physical_locations == 0
    assert result.corridor.db_queries == 1


@pytest.mark.django_db
def test_pipeline_flags_ambiguous_repeat_encounters():
    start = (-110.0, 38.0)
    leg = walk(start, [(0, 5_000), (90, 300), (180, 5_000)], spacing_m=50)
    add_station("between_passes", *offset(*offset(*start, 0, 2_500), 90, 150))
    result = build_route_corridor(
        coords(leg[0]), coords(leg[-1]), client=client_for(route_payload([leg]), [])
    )
    (cand,) = result.corridor.candidates
    assert cand.projection_ambiguous is True
    assert len(cand.occurrences) == 2
    assert cand.chainage_m == cand.occurrences[0].chainage_m
    assert result.corridor.ambiguous_locations == 1


@pytest.mark.django_db
def test_validation_happens_before_any_http():
    calls = []
    client = client_for(route_payload([U_ROUTE]), calls)
    with pytest.raises(InvalidLocation):
        build_route_corridor({"lat": -97.0, "lon": 33.0}, coords(U_ROUTE[-1]), client=client)
    with pytest.raises(InvalidParameter):
        build_route_corridor(
            coords(U_ROUTE[0]), coords(U_ROUTE[-1]), client=client, corridor_m=50_000
        )
    assert calls == []
