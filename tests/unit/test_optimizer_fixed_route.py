from decimal import Decimal
from fractions import Fraction

import pytest

from routing.services.fuel_model import FuelPlan, FuelProblem, Infeasible, StationOption
from routing.services.fuel_simulation import validate_plan
from routing.services.optimizer import baseline_plan, fixed_route_plan, plan_trip


def st(sid, x, price, **kw):
    return StationOption(sid, x, Decimal(price), **kw)


def solve(distance, stations=(), **kw) -> FuelPlan:
    problem = FuelProblem(distance, tuple(stations), **kw)
    plan = fixed_route_plan(problem)
    assert isinstance(plan, FuelPlan), plan
    assert validate_plan(problem, plan) == []
    return plan


def buys(plan):
    return [(s.option.station_id, s.purchase_gal) for s in plan.stops]


def infeasible(distance, stations=(), **kw) -> Infeasible:
    plan = fixed_route_plan(FuelProblem(distance, tuple(stations), **kw))
    assert isinstance(plan, Infeasible), plan
    return plan


def test_contract_worked_example():
    plan = solve(1100, [st("B", 480, "3.20"), st("C", 760, "2.80")])
    assert buys(plan) == [("B", 26), ("C", 34)]
    assert plan.purchase_cost_usd == Decimal("178.4")
    assert [s.cost_usd for s in plan.stops] == [Decimal("83.2"), Decimal("95.2")]
    assert plan.starting_fuel_gal == 50
    assert plan.fuel_consumed_gal == 110
    assert plan.fuel_purchased_gal == 60
    assert plan.remaining_fuel_gal == 0
    b, c = plan.stops
    assert (b.fuel_on_arrival_gal, b.fuel_on_departure_gal) == (2, 28)
    assert (c.fuel_on_arrival_gal, c.fuel_on_departure_gal) == (0, 34)
    assert (b.route_miles_from_previous, c.route_miles_from_previous) == (480, 280)


def test_worked_example_with_expensive_station_at_start_is_unchanged():
    plan = solve(1100, [st("A", 0, "3.90"), st("B", 480, "3.20"), st("C", 760, "2.80")])
    assert buys(plan) == [("B", 26), ("C", 34)]


def test_trip_shorter_than_full_range_needs_no_stop():
    plan = solve(320, [st("A", 100, "2.00")])
    assert plan.stops == ()
    assert plan.purchase_cost_usd == 0
    assert plan.remaining_fuel_gal == 18


def test_exactly_500_miles_on_a_full_tank():
    plan = solve(500, [st("A", 250, "2.00")])
    assert plan.stops == () and plan.remaining_fuel_gal == 0


def test_exactly_500_miles_with_reserve_needs_fuel():
    plan = solve(500, [st("A", 250, "2.00")], reserve_gal=5)
    assert buys(plan) == [("A", 5)]
    assert plan.remaining_fuel_gal == 5


def test_empty_tank_with_station_at_start():
    plan = solve(300, [st("A", 0, "3.00")], initial_fuel_gal=0)
    assert buys(plan) == [("A", 30)]
    assert plan.stops[0].fuel_on_arrival_gal == 0
    assert plan.starting_fuel_consumed_gal == 0


def test_empty_tank_without_station_at_start_is_infeasible():
    result = infeasible(300, [st("A", 1, "3.00")], initial_fuel_gal=0)
    assert result.reason == "first_station_unreachable"
    assert result.reachable_mi == 0 and result.blocked_at_mi == 1


def test_partial_tank_reaches_first_station():
    plan = solve(500, [st("A", 90, "3.00")], initial_fuel_gal=10)
    assert buys(plan) == [("A", 40)]
    assert plan.stops[0].fuel_on_arrival_gal == 1


def test_partial_tank_cannot_reach_first_station():
    result = infeasible(600, [st("A", 120, "3.00")], initial_fuel_gal=10)
    assert result.reason == "first_station_unreachable"
    assert result.reachable_mi == 100
    assert "120.0" in result.message


def test_full_tank_default_matches_explicit_50():
    stations = [st("A", 300, "3.00"), st("B", 700, "2.50")]
    assert buys(solve(900, stations)) == buys(solve(900, stations, initial_fuel_gal=50))


def test_gap_between_stations_exceeds_range():
    result = infeasible(1500, [st("A", 400, "3.00"), st("B", 901, "3.00")])
    assert result.reason == "station_gap_exceeds_range"
    assert result.reachable_mi == 900 and result.blocked_at_mi == 901


def test_destination_beyond_last_station_range():
    result = infeasible(1000, [st("A", 400, "3.00")])
    assert result.reason == "destination_unreachable"


def test_reserve_makes_last_leg_unreachable():
    solve(900, [st("A", 400, "3.00")])
    assert infeasible(900, [st("A", 400, "3.00")], reserve_gal=1).reason == (
        "destination_unreachable"
    )


def test_route_with_no_stations():
    assert solve(450).remaining_fuel_gal == 5
    assert infeasible(501).reason == "no_fuel_stations"


def test_buys_only_enough_to_reach_the_nearest_cheaper_station():
    plan = solve(600, [st("A", 0, "4.00"), st("B", 100, "3.00"), st("C", 200, "2.00")],
                 initial_fuel_gal=0)
    assert buys(plan) == [("A", 10), ("B", 10), ("C", 40)]
    assert plan.purchase_cost_usd == Decimal("150")


def test_partial_refuelling_beats_filling_up():
    problem = FuelProblem(800, (st("A", 0, "3.00"), st("B", 300, "2.00")), initial_fuel_gal=0)
    result = plan_trip(problem)
    assert buys(result.fixed_route) == [("A", 30), ("B", 50)]
    assert result.fixed_route.purchase_cost_usd == Decimal("190")
    assert result.baseline.purchase_cost_usd == Decimal("210")
    assert result.savings_usd == Decimal("20")


def test_cheapest_station_per_window_is_not_enough():
    stations = [st("A", 0, "2.00"), st("B", 499, "3.00"), st("C", 501, "2.50")]
    plan = solve(1000, stations, initial_fuel_gal=0)
    assert buys(plan) == [("A", 50), ("B", Fraction(1, 10)), ("C", Fraction(499, 10))]
    assert plan.purchase_cost_usd == Decimal("225.05")
    without_b = fixed_route_plan(
        FuelProblem(1000, (stations[0], stations[2]), initial_fuel_gal=0)
    )
    assert isinstance(without_b, Infeasible)


def test_equal_prices_are_deterministic():
    plan = solve(700, [st("A", 0, "3.00"), st("B", 250, "3.00")], initial_fuel_gal=0)
    assert buys(plan) == [("A", 50), ("B", 20)]
    assert plan.purchase_cost_usd == Decimal("210")
    tie = [st("Z", 100, "3.00"), st("Y", 100, "3.00"), st("X", 100, "3.00", colocated_rank=-1)]
    assert buys(solve(550, tie)) == [("X", 5)]


def test_colocated_stations_buy_only_at_the_cheapest():
    stations = [
        st("pricey", 300, "3.10", location_id="pl_1", colocated_rank=2),
        st("cheap", 300, "3.00", location_id="pl_1", colocated_rank=1),
    ]
    plan = solve(800, stations)
    assert buys(plan) == [("cheap", 30)]


def test_station_reached_twice_on_a_looping_route():
    stations = [
        st("loop", 100, "2.00", location_id="pl_9", encounter=0),
        st("mid", 400, "4.00"),
        st("loop", 550, "2.00", location_id="pl_9", encounter=1),
    ]
    plan = solve(1000, stations, initial_fuel_gal=10)
    assert [(s.option.station_id, s.option.encounter) for s in plan.stops] == [
        ("loop", 0),
        ("loop", 1),
    ]
    assert buys(plan) == [("loop", 50), ("loop", 40)]


def test_destination_reserve_is_met_exactly():
    plan = solve(400, [st("A", 200, "3.00")], reserve_gal=15)
    assert buys(plan) == [("A", 5)]
    assert plan.remaining_fuel_gal == 15


def test_zero_length_journeys():
    assert solve(0, initial_fuel_gal=0).stops == ()
    plan = solve(0, [st("A", 0, "3.00")], initial_fuel_gal=0, reserve_gal=5)
    assert buys(plan) == [("A", 5)] and plan.fuel_consumed_gal == 0
    assert infeasible(0, initial_fuel_gal=0, reserve_gal=5).reason == "no_fuel_stations"


def test_money_uses_exact_decimal_prices():
    plan = solve(800, [st("A", 300, "3.10233333")])
    assert buys(plan) == [("A", 30)]
    assert plan.purchase_cost_usd == Decimal("93.0699999")
    third = solve(Fraction(1510, 3), [st("A", 10, "3.00")])
    assert third.stops[0].purchase_gal == Fraction(1, 3)
    assert third.purchase_cost_usd == Decimal("1")


def test_starting_fuel_valuation_uses_fifo_and_is_never_invented():
    stations = [st("B", 480, "3.20"), st("C", 760, "2.80")]
    assert solve(1100, stations).starting_fuel_consumed_cost_usd is None
    plan = solve(1100, stations, initial_fuel_price_per_gal=Decimal("3.50"))
    assert plan.starting_fuel_consumed_gal == 50
    assert plan.starting_fuel_consumed_cost_usd == Decimal("175")
    short = solve(200, initial_fuel_price_per_gal=Decimal("3.50"))
    assert short.starting_fuel_consumed_gal == 20
    assert short.starting_fuel_consumed_cost_usd == Decimal("70")


@pytest.mark.parametrize("initial", [0, Fraction(25, 2), 50])
def test_baseline_uses_same_starting_fuel(initial):
    problem = FuelProblem(
        900, (st("A", 0, "3.00"), st("B", 400, "2.50"), st("C", 700, "3.50")),
        initial_fuel_gal=initial,
    )
    base = baseline_plan(problem, detours=False)
    opt = fixed_route_plan(problem)
    assert base.starting_fuel_gal == opt.starting_fuel_gal == initial
    assert base.remaining_fuel_gal == opt.remaining_fuel_gal == 0
    assert opt.purchase_cost_exact <= base.purchase_cost_exact
