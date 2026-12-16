"""Fuel optimizer on the four recorded Phase 0 routes and the private station dataset.

Skipped when private data or recorded routes are absent (e.g. CI).
"""

from pathlib import Path

import pytest

from routing.services.fuel_inputs import problem_from_candidates
from routing.services.fuel_model import FuelPlan
from routing.services.fuel_simulation import validate_plan
from routing.services.geoapify import CallBudget, CallStats
from routing.services.locations import LatLon
from routing.services.optimizer import plan_trip
from routing.services.recorded import load_recorded, recorded_client, recorded_params
from routing.services.route_corridor import corridor_candidates
from stations.services.import_pipeline import (
    import_fuel_stations_csv,
    import_station_coordinates_csv,
)

CSV = Path("data/input/fuel-prices-for-be-assessment.csv")
MATCHES = Path("data/processed/atp-match-full.csv")
MILE = 1609.344
INITIAL_GAL = (50, 35, 20, 10, 5, 0)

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
def test_real_routes_plan_and_validate(imported_stations):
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
        candidates = corridor_candidates(route, MILE).candidates
        assert candidates, name
        for initial in INITIAL_GAL:
            problem = problem_from_candidates(
                candidates,
                route.distance_m,
                initial_fuel_gallons=initial,
            )
            result = plan_trip(problem)
            for label, plan in (
                ("optimized", result.optimized),
                ("fixed", result.fixed_route),
                ("baseline", result.baseline),
            ):
                if isinstance(plan, FuelPlan):
                    assert validate_plan(problem, plan) == [], (name, initial, label)
                    for stop in plan.stops:
                        assert 0 < stop.purchase_gal <= 50
                        assert stop.fuel_on_departure_gal <= 50
                        assert stop.fuel_on_arrival_gal >= 0
            if (
                isinstance(result.optimized, FuelPlan)
                and isinstance(result.baseline, FuelPlan)
                and result.optimized.remaining_fuel_gal == result.baseline.remaining_fuel_gal
            ):
                assert result.savings_usd is not None
                assert result.optimized.purchase_cost_exact <= result.baseline.purchase_cost_exact


@pytest.mark.django_db(transaction=True)
def test_dallas_austin_contract_scale(imported_stations):
    recorded = load_recorded()["dallas_austin"]
    a, b = recorded_params(recorded)["waypoints"].split("|")
    client = recorded_client(load_recorded())
    route = client.route(
        LatLon(*map(float, a.split(","))),
        LatLon(*map(float, b.split(","))),
        CallBudget(),
        CallStats(),
    )
    problem = problem_from_candidates(
        corridor_candidates(route, MILE).candidates,
        route.distance_m,
        initial_fuel_gallons=50,
    )
    trip = plan_trip(problem)
    assert isinstance(trip.optimized, FuelPlan)
    assert trip.optimized.includes_detours
    assert validate_plan(problem, trip.optimized) == []