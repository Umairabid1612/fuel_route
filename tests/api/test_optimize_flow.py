import httpx
import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient

from routing.services.geoapify import GeoapifyClient
from tests.integration.test_corridor_query import add_station
from tests.routing_support import coords, offset, route_payload, walk

ORIGIN = (-97.0, 33.0)
U_ROUTE = walk(ORIGIN, [(0, 50_000), (90, 10_000), (180, 50_000)], spacing_m=250)


def pipeline_client(payload, calls):
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=payload)

    return GeoapifyClient(
        "k", http=httpx.Client(transport=httpx.MockTransport(handler)), cache=cache
    )


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def corridor_stations():
    top = offset(*U_ROUTE[220], 0, 300)
    late = offset(*U_ROUTE[432], 90, 400)
    add_station("late_but_near_origin", *late, price="3.10")
    add_station("top", *top, price="3.90")
    return top, late


@pytest.mark.django_db
def test_coordinate_trip_returns_geojson_and_fuel_summary(api, corridor_stations, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "routing.views._provider_client",
        lambda: pipeline_client(route_payload([U_ROUTE]), calls),
    )
    start, finish = U_ROUTE[0], U_ROUTE[-1]
    resp = api.post(
        reverse("optimize-route"),
        {"start": coords(start), "finish": coords(finish), "initial_fuel_gallons": 50},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    data = resp.json()
    assert data["feasible"] is True
    assert data["route"]["geometry"]["type"] in ("LineString", "MultiLineString")
    assert data["fuel_plan"]["fuel_purchased_gallons"] == "0"
    assert data["metadata"]["external_calls"]["http_attempts"] == 1
    assert "optimizer_ms" in data["metadata"]["timings_ms"]
    assert data["assumptions"]["tank_capacity_gallons"] == "50"


@pytest.mark.django_db
def test_cached_second_request_makes_no_provider_calls(api, corridor_stations, monkeypatch):
    calls = []
    client = pipeline_client(route_payload([U_ROUTE]), calls)
    monkeypatch.setattr("routing.views._provider_client", lambda: client)
    body = {"start": coords(U_ROUTE[0]), "finish": coords(U_ROUTE[-1])}
    first = api.post(reverse("optimize-route"), body, format="json")
    second = api.post(reverse("optimize-route"), body, format="json")
    assert first.status_code == 200 and second.status_code == 200
    assert len(calls) == 1
    assert second.json()["metadata"]["external_calls"]["http_attempts"] == 0
    assert second.json()["metadata"]["external_calls"]["cache_hits_by_api"] == {"route": 1}


@pytest.mark.django_db
def test_partial_tank_can_be_infeasible(api, corridor_stations, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "routing.views._provider_client",
        lambda: pipeline_client(route_payload([U_ROUTE]), calls),
    )
    resp = api.post(
        reverse("optimize-route"),
        {"start": coords(U_ROUTE[0]), "finish": coords(U_ROUTE[-1]), "initial_fuel_gallons": 0},
        format="json",
    )
    assert resp.status_code == 422
    data = resp.json()
    assert data["feasible"] is False
    assert data["error"]["code"] == "fuel_plan_infeasible"
    assert data["route"]["geometry"]["type"] in ("LineString", "MultiLineString")


@pytest.mark.django_db
def test_initial_fuel_price_optional_valuation(api, corridor_stations, monkeypatch):
    monkeypatch.setattr(
        "routing.views._provider_client",
        lambda: pipeline_client(route_payload([U_ROUTE]), []),
    )
    with_price = api.post(
        reverse("optimize-route"),
        {
            "start": coords(U_ROUTE[0]),
            "finish": coords(U_ROUTE[-1]),
            "initial_fuel_price_per_gallon": "3.50",
        },
        format="json",
    )
    without = api.post(
        reverse("optimize-route"),
        {"start": coords(U_ROUTE[0]), "finish": coords(U_ROUTE[-1])},
        format="json",
    )
    assert with_price.status_code == 200, with_price.json()
    assert without.status_code == 200
    assert with_price.json()["fuel_plan"]["initial_fuel_consumed_cost_usd"] is not None
    assert without.json()["fuel_plan"]["initial_fuel_consumed_cost_usd"] is None
    assert (
        with_price.json()["fuel_plan"].get("estimated_total_fuel_consumed_value_usd") is not None
    )