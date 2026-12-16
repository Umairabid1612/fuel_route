"""Coverage regression on the four recorded Phase 0 routes using the private local dataset.

Skipped when the private CSV, match file or recorded routes are absent (e.g. in CI).
"""

from pathlib import Path

import numpy as np
import pytest

from routing.services.geoapify import CallBudget, CallStats
from routing.services.locations import LatLon
from routing.services.recorded import (
    FIXTURE_SOURCE,
    load_recorded,
    recorded_client,
    recorded_params,
)
from routing.services.route_corridor import corridor_candidates
from stations.models import PhysicalLocation
from stations.services.import_pipeline import (
    import_fuel_stations_csv,
    import_station_coordinates_csv,
)

CSV = Path("data/input/fuel-prices-for-be-assessment.csv")
MATCHES = Path("data/processed/atp-match-full.csv")
MILE = 1609.344

VERTICES = {
    "dallas_austin": 3011,
    "chicago_dallas": 9562,
    "newyork_losangeles": 38479,
    "kansascity_saltlakecity": 10468,
}
# Phase 0 (EPSG:5070 Albers) counts. At 5 mi, Kansas City→Salt Lake City is 47 here vs 48 in
# Phase 0: Maverik #669 is 8,042.9 m away in scaled Albers but 8,077.4 m on the spheroid.
EXPECTED = {
    1: {
        "dallas_austin": 4,
        "chicago_dallas": 46,
        "newyork_losangeles": 116,
        "kansascity_saltlakecity": 35,
    },
    2: {
        "dallas_austin": 4,
        "chicago_dallas": 48,
        "newyork_losangeles": 124,
        "kansascity_saltlakecity": 37,
    },
    5: {
        "dallas_austin": 5,
        "chicago_dallas": 57,
        "newyork_losangeles": 145,
        "kansascity_saltlakecity": 47,
    },
}

pytestmark = pytest.mark.skipif(
    not (CSV.is_file() and MATCHES.is_file() and len(load_recorded()) == 4),
    reason="private assessment data or recorded Phase 0 routes not available",
)


@pytest.mark.django_db
def test_phase0_routes_coverage_and_chainage():
    import_fuel_stations_csv(CSV)
    import_station_coordinates_csv(MATCHES)
    assert PhysicalLocation.objects.count() == 2289

    recorded = load_recorded()
    client = recorded_client(recorded)
    for name, payload in recorded.items():
        a, b = recorded_params(payload)["waypoints"].split("|")
        route = client.route(
            LatLon(*map(float, a.split(","))),
            LatLon(*map(float, b.split(","))),
            CallBudget(),
            CallStats(),
        )
        geom = route.geometry
        assert route.source == FIXTURE_SOURCE
        assert geom.vertex_count == VERTICES[name]
        assert geom.calibration == "provider_steps"
        assert abs(geom.reconciliation_ratio - 1) < 0.005
        assert geom.vertex_chainage_m[-1] == pytest.approx(route.distance_m)
        assert (np.diff(geom.vertex_chainage_m) >= 0).all()

        for miles, expected in EXPECTED.items():
            result = corridor_candidates(route, miles * MILE)
            assert len(result.candidates) == expected[name], (name, miles)
            assert result.unresolved == []
            assert result.db_queries == 1
            chain = [c.chainage_m for c in result.candidates]
            assert chain == sorted(chain)
            assert 0 <= chain[0] and chain[-1] <= route.distance_m
            for c in result.candidates:
                assert c.lateral_m <= miles * MILE + 20
                assert all(o.lateral_m <= miles * MILE + 20 for o in c.occurrences)
            if miles == 1:
                assert result.ambiguous_locations == 0
        if name == "kansascity_saltlakecity":
            five = corridor_candidates(route, 5 * MILE)
            assert "71604" not in {c.opis_id for c in five.candidates}
