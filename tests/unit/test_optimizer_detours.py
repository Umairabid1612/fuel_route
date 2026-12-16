from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace

import pytest

from routing.services.errors import InvalidParameter
from routing.services.fuel_inputs import problem_from_candidates
from routing.services.fuel_model import FuelPlan, FuelProblem, Infeasible, StationOption
from routing.services.fuel_simulation import validate_plan
from routing.services.optimizer import detour_aware_plan, fixed_route_plan, plan_trip


def st(sid, x, price, detour=0, **kw):
    return StationOption(sid, x, Decimal(price), Fraction(detour), **kw)


def solve(distance, stations, **kw) -> FuelPlan:
    problem = FuelProblem(distance, tuple(stations), **kw)
    plan = detour_aware_plan(problem)
    assert isinstance(plan, FuelPlan), plan
    assert plan.includes_detours
    assert validate_plan(problem, plan) == []
    return plan


def test_detour_is_driven_out_and_back():
    plan = solve(300, [st("A", 50, "3.00", detour=2)], initial_fuel_gal=10)
    (stop,) = plan.stops
    assert stop.route_fuel_on_arrival_gal == 5
    assert stop.fuel_on_arrival_gal == Fraction(48, 10)
    assert stop.purchase_gal == Fraction(204, 10)
    assert stop.fuel_on_departure_gal == Fraction(252, 10)
    assert stop.route_fuel_on_rejoin_gal == 25
    assert stop.driving_miles_from_previous == 52
    assert plan.detour_miles == 4 and plan.driving_miles == 304
    assert plan.fuel_consumed_gal == Fraction(304, 10)
    assert plan.remaining_fuel_gal == 0


def test_tank_limit_applies_at_the_station_after_the_outbound_detour():
    plan = solve(1000, [st("A", 450, "2.00", detour=5), st("B", 900, "3.00")])
    a, b = plan.stops
    assert a.fuel_on_arrival_gal == Fraction(45, 10)
    assert a.fuel_on_departure_gal == 50
    assert a.route_fuel_on_rejoin_gal == Fraction(495, 10)
    assert (a.purchase_gal, b.purchase_gal) == (Fraction(455, 10), Fraction(55, 10))


def test_detours_can_make_a_feasible_route_infeasible():
    stations = [st("A", 100, "3.00"), st("B", 600, "3.00", detour=1)]
    problem = FuelProblem(1000, tuple(stations))
    assert isinstance(fixed_route_plan(problem), FuelPlan)
    result = detour_aware_plan(problem)
    assert isinstance(result, Infeasible)
    assert result.reason == "infeasible_with_estimated_detours"
    assert result.reachable_mi == 600


def test_first_station_unreachable_because_of_its_detour():
    problem = FuelProblem(200, (st("A", 99, "3.00", detour=2),), initial_fuel_gal=10)
    assert isinstance(fixed_route_plan(problem), FuelPlan)
    result = detour_aware_plan(problem)
    assert result.reason == "first_station_unreachable"


def test_detour_cost_can_change_the_chosen_station():
    stations = [st("P", 50, "3.00"), st("Q", 60, "2.90", detour=20)]
    problem = FuelProblem(500, tuple(stations), initial_fuel_gal=10)
    fixed = fixed_route_plan(problem)
    detour = detour_aware_plan(problem)
    assert [(s.option.station_id, s.purchase_gal) for s in fixed.stops] == [("Q", 40)]
    assert fixed.purchase_cost_usd == Decimal("116")
    assert [(s.option.station_id, s.purchase_gal) for s in detour.stops] == [("P", 40)]
    assert detour.purchase_cost_usd == Decimal("120")


def test_each_route_encounter_is_considered_and_visited_once():
    stations = [
        st("S", 100, "2.50", detour=3, location_id="pl_s", encounter=0),
        st("S", 104, "2.50", detour=Fraction(1, 5), location_id="pl_s", encounter=1),
        st("T", 110, "3.50"),
    ]
    plan = solve(500, stations, initial_fuel_gal=12)
    assert [(s.option.station_id, s.option.encounter) for s in plan.stops] == [("S", 1)]
    assert plan.stops[0].purchase_gal == Fraction(3804, 100)


def test_colocated_members_share_one_visit():
    stations = [
        st("pricey", 300, "3.10", detour=1, location_id="pl_1", colocated_rank=2),
        st("cheap", 300, "3.00", detour=1, location_id="pl_1", colocated_rank=1),
    ]
    plan = solve(790, stations)
    assert [s.option.station_id for s in plan.stops] == ["cheap"]


def test_plan_trip_reports_savings_only_under_the_same_model():
    stations = [st("A", 0, "3.00"), st("B", 300, "2.00", detour=1)]
    result = plan_trip(FuelProblem(790, tuple(stations), initial_fuel_gal=0))
    assert result.optimized.includes_detours and result.baseline.includes_detours
    assert not result.fixed_route.includes_detours
    assert result.optimized.remaining_fuel_gal == result.baseline.remaining_fuel_gal
    expected = result.baseline.purchase_cost_exact - result.optimized.purchase_cost_exact
    assert Fraction(result.savings_usd) == expected
    assert result.fixed_route.purchase_cost_exact <= result.optimized.purchase_cost_exact


def test_savings_unavailable_when_baseline_is_infeasible():
    stations = [
        st("near", 300, "3.00"),
        st("far_offroad", 310, "3.00", detour=20),
        st("next", 795, "3.00"),
    ]
    result = plan_trip(FuelProblem(1200, tuple(stations)))
    assert [s.option.station_id for s in result.optimized.stops] == ["near", "next"]
    assert isinstance(result.baseline, Infeasible)
    assert result.baseline.reason == "baseline_stranded"
    assert result.savings_usd is None
    assert "baseline" in result.savings_note


def candidate(opis, location, occurrences, price="3.00", rank=1):
    return SimpleNamespace(
        opis_id=opis,
        physical_location_key=location,
        colocated_rank=rank,
        median_price=Decimal(price),
        occurrences=tuple(SimpleNamespace(chainage_m=c, lateral_m=lat) for c, lat in occurrences),
    )


def test_candidates_become_one_option_per_route_occurrence():
    mile = float(Decimal("1609.344"))
    problem = problem_from_candidates(
        [candidate("71", "pl_a", [(100 * mile, 0.5 * mile), (300 * mile, 2 * mile)])],
        500 * mile,
        initial_fuel_gallons=Decimal("20"),
    )
    assert abs(problem.route_distance_mi - 500) < Fraction(1, 10**9)
    assert problem.initial_fuel_gal == 20
    first, second = problem.stations
    assert abs(first.position_mi - 100) < Fraction(1, 10**9)
    assert abs(first.detour_one_way_mi - Fraction(1, 2)) < Fraction(1, 10**9)
    assert first.encounter == 0
    assert abs(second.position_mi - 300) < Fraction(1, 10**9)
    assert abs(second.detour_one_way_mi - 2) < Fraction(1, 10**9)
    assert second.encounter == 1
    assert first.visit_key != second.visit_key


def test_candidate_chainage_overshoot_is_clamped_only_within_one_metre():
    end = 100 * float(Decimal("1609.344"))
    problem = problem_from_candidates([candidate("1", "pl", [(end + 0.5, 10.0)])], end)
    assert abs(problem.stations[0].position_mi - 100) < Fraction(1, 10**9)
    with pytest.raises(InvalidParameter):
        problem_from_candidates([candidate("1", "pl", [(end + 5.0, 10.0)])], end)


def test_default_starting_fuel_from_candidates_is_full_tank():
    assert problem_from_candidates([], 1000.0).initial_fuel_gal == 50
