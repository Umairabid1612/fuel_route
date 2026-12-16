from decimal import Decimal
from pathlib import Path

import pytest
from django.test import Client

from stations.models import FuelStation, PhysicalLocation, StationLocationProvenance
from stations.services.import_pipeline import (
    import_fuel_stations_csv,
    import_station_coordinates_csv,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


@pytest.mark.django_db
def test_import_pipeline_idempotent():
    fuel = FIXTURES / "sample_fuel.csv"
    matches = FIXTURES / "sample_matches.csv"

    s1 = import_fuel_stations_csv(fuel)
    s2 = import_fuel_stations_csv(fuel)
    assert s1.stations_created == 3
    assert s1.observations_created == 4
    assert s2.stations_created == 0
    assert s2.observations_created == 0

    c1 = import_station_coordinates_csv(matches)
    c2 = import_station_coordinates_csv(matches)
    assert c1.accepted_with_coords == 2
    assert c2.provenance_rows == 0
    assert FuelStation.objects.filter(optimization_eligible=True).count() == 2
    assert PhysicalLocation.objects.count() == 2

    st = FuelStation.objects.get(pk="101")
    assert st.median_price == Decimal("3.55")
    assert StationLocationProvenance.objects.filter(status="ambiguous").count() == 1


@pytest.mark.django_db
def test_health_endpoint():
    client = Client()
    response = client.get("/health/")
    assert response.status_code == 200
    body = response.json()
    assert body["checks"]["postgis_extension"] is True