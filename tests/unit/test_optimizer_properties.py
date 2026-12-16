from decimal import Decimal
from fractions import Fraction

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from routing.services.fuel_model import FuelPlan, FuelProblem, Infeasible, StationOption
from routing.services.fuel_simulation import validate_plan
from routing.services.optimizer import (
    baseline_plan,
    detour_aware_plan,
    fixed_route_plan,
    plan_trip,
)
from tests.fuel_oracles import ORACLE_TOLERANCE_USD, lp_fixed_route_cost, milp_detour_cost

MILP_TOLERANCE_USD = 1e-5


def stations_strategy(n_max: int, *, with_detours: bool, distance):
    price = st.decimals(
        min_value=Decimal("1.00"),
        max_value=Decimal("6.00"),
        places=2,
        allow_nan=False,
        allow_infinity=False,
    )
    pos = st.decimals(
        min_value=Decimal("0"),
        max_value=Decimal(str(float(distance))),
        places=3,
        allow_nan=False,
        allow_infinity=False,
    )

    def one(i: int):
        detour = (
            st.decimals(
                min_value=Decimal("0"),
                max_value=Decimal("25"),
                places=3,
                allow_nan=False,
                allow_infinity=False,
            )
            if with_detours
            else st.just(Decimal("0"))
        )
        return st.builds(
            StationOption,
            station_id=st.just(f"S{i}"),
            position_mi=pos,
            price_per_gal=price,
            detour_one_way_mi=detour,
            location_id=st.just(f"L{i}"),
            encounter=st.just(0),
            colocated_rank=st.just(0),
        )

    return st.lists(st.integers(0, max(0, n_max - 1)), max_size=n_max, unique=True).flatmap(
        lambda idxs: st.tuples(*(one(i) for i in idxs))
    )


def _miles(max_value: float):
    return st.decimals(
        min_value=Decimal("0"),
        max_value=Decimal(str(max_value)),
        places=3,
        allow_nan=False,
        allow_infinity=False,
    )


@st.composite
def problems(draw, n_max=8, with_detours=False, distance_max=2500.0):
    distance = Fraction(draw(_miles(distance_max)))
    stations = draw(stations_strategy(n_max, with_detours=with_detours, distance=distance))
    initial = Fraction(draw(_miles(50.0)))
    reserve = Fraction(draw(_miles(15.0)))
    return FuelProblem(distance, stations, initial_fuel_gal=initial, reserve_gal=reserve)


@settings(max_examples=300)
@given(problems(n_max=10, with_detours=False))
def test_fixed_route_matches_lp_oracle(problem):
    plan = fixed_route_plan(problem)
    oracle = lp_fixed_route_cost(problem)
    if isinstance(plan, Infeasible):
        assert oracle is None
        return
    assert oracle is not None
    assert validate_plan(problem, plan) == []
    assert abs(float(plan.purchase_cost_exact) - oracle) <= ORACLE_TOLERANCE_USD


@settings(max_examples=150)
@given(problems(n_max=8, with_detours=True, distance_max=1800.0))
def test_detour_plan_matches_milp_oracle(problem):
    plan = detour_aware_plan(problem)
    oracle = milp_detour_cost(problem)
    if isinstance(plan, Infeasible):
        assert oracle is None
        return
    assert oracle is not None
    assert validate_plan(problem, plan) == []
    assert abs(float(plan.purchase_cost_exact) - oracle) <= MILP_TOLERANCE_USD


@settings(max_examples=200)
@given(problems(n_max=12, with_detours=True))
def test_every_feasible_plan_passes_trajectory_simulation(problem):
    for plan in (
        fixed_route_plan(problem),
        detour_aware_plan(problem),
        baseline_plan(problem, detours=True),
        baseline_plan(problem, detours=False),
    ):
        if isinstance(plan, FuelPlan):
            assert validate_plan(problem, plan) == []


@settings(max_examples=200)
@given(problems(n_max=12, with_detours=False))
def test_zero_detour_dp_matches_greedy_via_plan_trip(problem):
    result = plan_trip(problem)
    fixed = result.fixed_route
    detour = result.optimized
    if isinstance(fixed, Infeasible):
        assert isinstance(detour, Infeasible)
        return
    assume(all(s.detour_one_way_mi == 0 for s in problem.stations))
    assert isinstance(detour, FuelPlan)
    assert float(detour.purchase_cost_exact) == float(fixed.purchase_cost_exact)


@settings(max_examples=200)
@given(problems(n_max=10, with_detours=True))
def test_fixed_route_cost_never_exceeds_detour_aware_cost(problem):
    fixed = fixed_route_plan(problem)
    detour = detour_aware_plan(problem)
    if isinstance(fixed, Infeasible):
        assert isinstance(detour, Infeasible)
        return
    if isinstance(detour, Infeasible):
        return
    assert fixed.purchase_cost_exact <= detour.purchase_cost_exact


@settings(max_examples=200)
@given(problems(n_max=10, with_detours=True))
def test_optimized_never_costs_more_than_baseline(problem):
    result = plan_trip(problem)
    if isinstance(result.optimized, Infeasible) or isinstance(result.baseline, Infeasible):
        return
    assert result.optimized.purchase_cost_exact <= result.baseline.purchase_cost_exact
    if result.savings_usd is not None:
        assert result.optimized.remaining_fuel_gal == result.baseline.remaining_fuel_gal


@settings(max_examples=200)
@given(problems(n_max=10, with_detours=False))
def test_baseline_feasible_iff_fixed_feasible_without_detours(problem):
    fixed = fixed_route_plan(problem)
    base = baseline_plan(problem, detours=False)
    assert isinstance(fixed, FuelPlan) == isinstance(base, FuelPlan)


@settings(max_examples=100)
@given(problems(n_max=8, with_detours=False), _miles(50.0))
def test_more_starting_fuel_never_raises_purchase_cost(problem, extra):
    richer = FuelProblem(
        problem.route_distance_mi,
        problem.stations,
        initial_fuel_gal=min(Fraction(50), problem.initial_fuel_gal + Fraction(extra)),
        reserve_gal=problem.reserve_gal,
    )
    assume(richer.initial_fuel_gal >= problem.initial_fuel_gal)
    a, b = fixed_route_plan(problem), fixed_route_plan(richer)
    if isinstance(a, Infeasible):
        return
    assert isinstance(b, FuelPlan)
    assert b.purchase_cost_exact <= a.purchase_cost_exact


@settings(max_examples=100)
@given(problems(n_max=8, with_detours=False))
def test_adding_a_station_never_raises_purchase_cost(problem):
    assume(len(problem.stations) >= 1)
    dropped = FuelProblem(
        problem.route_distance_mi,
        problem.stations[:-1],
        initial_fuel_gal=problem.initial_fuel_gal,
        reserve_gal=problem.reserve_gal,
    )
    with_all = fixed_route_plan(problem)
    without = fixed_route_plan(dropped)
    if isinstance(without, Infeasible):
        return
    assert isinstance(with_all, FuelPlan)
    assert with_all.purchase_cost_exact <= without.purchase_cost_exact


@settings(max_examples=150)
@given(problems(n_max=10, with_detours=False))
def test_purchases_are_non_negative_and_within_capacity(problem):
    plan = fixed_route_plan(problem)
    if isinstance(plan, Infeasible):
        return
    for stop in plan.stops:
        assert stop.purchase_gal > 0
        assert stop.fuel_on_departure_gal <= 50
        assert stop.fuel_on_arrival_gal >= 0
    assert plan.fuel_purchased_gal == sum((s.purchase_gal for s in plan.stops), Fraction(0))
