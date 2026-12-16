"""Regression: fractional starting fuel must not 500 when a stop is serialized.

Austin → Dallas at 12.5 gal returned HTTP 500 text/html. The plan itself succeeded.
Serialization multiplied purchase gallons (Fraction) by the station price (Decimal).
"""

import httpx
import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient

from routing.services.geoapify import GeoapifyClient
from tests.integration.test_corridor_query import add_station
from tests.routing_support import coords, offset, route_payload, walk

MILE = 1609.344
START = (-100.0, 40.0)


def _client(payload, calls):
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=payload)

    transport = httpx.MockTransport(handler)
    return GeoapifyClient("k", http=httpx.Client(transport=transport), cache=cache)


@pytest.fixture
def long_trip(monkeypatch):
    cache.clear()
    leg = walk(START, [(90, 200 * MILE)], spacing_m=5000)
    station = offset(*offset(*START, 90, 80 * MILE), 0, 300)
    add_station("midway", *station, price="3.20", name="Midway Fuel")
    calls: list = []
    monkeypatch.setattr(
        "routing.views._provider_client",
        lambda: _client(route_payload([leg], geometry_type="LineString"), calls),
    )
    return coords(leg[0]), coords(leg[-1]), calls


@pytest.mark.django_db
@pytest.mark.parametrize("gallons", [0, 12.5, 25, 37.5, 50])
def test_fractional_starting_fuel_is_json_not_500(long_trip, gallons):
    start, finish, calls = long_trip
    response = APIClient().post(
        reverse("optimize-route"),
        {"start": start, "finish": finish, "initial_fuel_gallons": gallons},
        format="json",
    )
    assert response.status_code != 500
    assert response["Content-Type"].startswith("application/json")
    body = response.json()
    assert "route" in body
    assert body["route"]["geometry"]["type"] == "LineString"
    if gallons == 0:
        assert response.status_code == 422
        assert body["feasible"] is False
        assert body["error"]["code"] == "fuel_plan_infeasible"
        assert body["optimized_stops"] == []
        return
    assert response.status_code == 200, body
    expected = {12.5: "25/2", 25: "25", 37.5: "75/2", 50: "50"}[gallons]
    assert body["fuel_plan"]["starting_fuel_gallons"] == expected
    if gallons == 12.5:
        assert body["fuel_plan"]["starting_fuel_gallons"] == "25/2"
        assert body["optimized_stops"], body["fuel_plan"]
        exact = body["optimized_stops"][0]["purchase_cost_usd_exact"]
        assert isinstance(exact, str) and exact.replace(".", "", 1).isdigit()
        assert "/" in body["optimized_stops"][0]["gallons_purchased"] or body["optimized_stops"][0][
            "gallons_purchased"
        ].isdigit()
    assert len(calls) == 1
