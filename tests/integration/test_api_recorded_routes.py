"""End-to-end API against recorded Phase 0 routes (Docker / private data)."""

from pathlib import Path

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from routing.services.recorded import load_recorded, recorded_client, recorded_params
from stations.services.import_pipeline import (
    import_fuel_stations_csv,
    import_station_coordinates_csv,
)

CSV = Path("data/input/fuel-prices-for-be-assessment.csv")
MATCHES = Path("data/processed/atp-match-full.csv")

pytestmark = pytest.mark.skipif(
    not (CSV.is_file() and MATCHES.is_file() and len(load_recorded()) == 4),
    reason="private assessment data or recorded Phase 0 routes not available",
)


@pytest.fixture
def imported_stations(django_db_blocker):
    with django_db_blocker.unblock():
        import_fuel_stations_csv(CSV)
        import_station_coordinates_csv(MATCHES)


@pytest.mark.django_db(transaction=True)
def test_dallas_austin_address_style_body(imported_stations, monkeypatch):
    recorded = load_recorded()
    payload = recorded["dallas_austin"]
    params = recorded_params(payload)
    a, b = params["waypoints"].split("|")
    lat_a, lon_a = map(float, a.split(","))
    lat_b, lon_b = map(float, b.split(","))
    client = recorded_client(recorded)
    monkeypatch.setattr("routing.views._provider_client", lambda: client)

    api = APIClient()
    body = {
        "start": {"lat": lat_a, "lon": lon_a},
        "finish": {"lat": lat_b, "lon": lon_b},
        "initial_fuel_gallons": 50,
    }
    resp = api.post(reverse("optimize-route"), body, format="json")
    assert resp.status_code == 200
    data = resp.json()
    assert data["feasible"] is True
    assert data["route"]["distance_m"] > 0
    assert len(data["route"]["geometry"]["coordinates"]) > 0
    assert data["metadata"]["external_calls"]["http_attempts"] == 1