"""Independent fuel-trajectory replay used to validate every plan.

This module does not reuse optimizer code. It walks the route event by event (drive along the
route, drive the outbound detour, buy, drive back) with exact rational arithmetic and reports
every violated invariant instead of trusting the plan's own numbers.
"""

from __future__ import annotations

from fractions import Fraction

from routing.services.fuel_model import (
    MILES_PER_GALLON,
    TANK_CAPACITY_GAL,
    FuelPlan,
    FuelProblem,
)

MONEY_TOLERANCE = Fraction(1, 10**20)


def _money_close(reported, exact: Fraction) -> bool:
    return abs(Fraction(reported) - exact) <= MONEY_TOLERANCE


def validate_plan(problem: FuelProblem, plan: FuelPlan) -> list[str]:
    """Return the list of violated invariants (empty when the plan is valid)."""
    errors: list[str] = []
    options = {st.option_id: st for st in problem.stations}
    fuel = problem.initial_fuel_gal
    position = Fraction(0)
    driven = Fraction(0)
    purchased = Fraction(0)
    cost = Fraction(0)
    visits: set[tuple[str, int]] = set()

    if plan.starting_fuel_gal != problem.initial_fuel_gal:
        errors.append("starting fuel differs from the problem")
    if plan.route_distance_mi != problem.route_distance_mi:
        errors.append("route distance differs from the problem")

    for n, stop in enumerate(plan.stops, start=1):
        option = options.get(stop.option.option_id)
        if option is None or option != stop.option:
            errors.append(f"stop {n}: station option is not part of the problem")
            continue
        if option.visit_key in visits:
            errors.append(f"stop {n}: physical location visited twice in one encounter")
        visits.add(option.visit_key)
        if option.position_mi < position:
            errors.append(f"stop {n}: stops are not in route order")
        detour = option.detour_one_way_mi if plan.includes_detours else Fraction(0)
        previous_detour = (
            plan.stops[n - 2].option.detour_one_way_mi if n > 1 and plan.includes_detours else 0
        )

        leg = option.position_mi - position
        fuel -= leg / MILES_PER_GALLON
        driven += leg
        if fuel < 0:
            errors.append(f"stop {n}: runs out of fuel before reaching the station's exit")
        if stop.route_fuel_on_arrival_gal != fuel:
            errors.append(f"stop {n}: reported route arrival fuel is wrong")
        if stop.route_miles_from_previous != leg:
            errors.append(f"stop {n}: reported route distance from previous stop is wrong")
        if stop.driving_miles_from_previous != previous_detour + leg + detour:
            errors.append(f"stop {n}: reported driving distance from previous stop is wrong")

        fuel -= detour / MILES_PER_GALLON
        driven += detour
        if fuel < 0:
            errors.append(f"stop {n}: runs out of fuel on the detour to the station")
        if stop.fuel_on_arrival_gal != fuel:
            errors.append(f"stop {n}: reported station arrival fuel is wrong")

        if stop.purchase_gal <= 0:
            errors.append(f"stop {n}: purchase must be positive")
        fuel += stop.purchase_gal
        purchased += stop.purchase_gal
        if fuel > TANK_CAPACITY_GAL:
            errors.append(f"stop {n}: tank capacity exceeded")
        if stop.fuel_on_departure_gal != fuel:
            errors.append(f"stop {n}: reported departure fuel is wrong")
        stop_cost = Fraction(option.price_per_gal) * stop.purchase_gal
        cost += stop_cost
        if not _money_close(stop.cost_usd, stop_cost):
            errors.append(f"stop {n}: reported cost is wrong")

        fuel -= detour / MILES_PER_GALLON
        driven += detour
        if fuel < 0:
            errors.append(f"stop {n}: runs out of fuel returning to the route")
        if stop.route_fuel_on_rejoin_gal != fuel:
            errors.append(f"stop {n}: reported rejoin fuel is wrong")
        position = option.position_mi

    leg = problem.route_distance_mi - position
    fuel -= leg / MILES_PER_GALLON
    driven += leg
    consumed = driven / MILES_PER_GALLON

    if fuel < problem.reserve_gal:
        errors.append("arrives below the destination reserve")
    if fuel != plan.remaining_fuel_gal:
        errors.append("reported remaining fuel is wrong")
    if purchased != plan.fuel_purchased_gal:
        errors.append("reported purchased fuel is wrong")
    if consumed != plan.fuel_consumed_gal:
        errors.append("reported consumed fuel is wrong")
    if driven != plan.driving_miles:
        errors.append("reported driving distance is wrong")
    if problem.initial_fuel_gal + purchased - consumed != plan.remaining_fuel_gal:
        errors.append("fuel is not conserved")
    if cost != plan.purchase_cost_exact or not _money_close(plan.purchase_cost_usd, cost):
        errors.append("reported total purchase cost is wrong")
    starting_used = min(problem.initial_fuel_gal, consumed)
    if plan.starting_fuel_consumed_gal != starting_used:
        errors.append("reported starting-fuel consumption is wrong")
    price0 = problem.initial_fuel_price_per_gal
    if price0 is None:
        if plan.starting_fuel_consumed_cost_usd is not None:
            errors.append("starting-fuel cost reported without a starting-fuel price")
    elif plan.starting_fuel_consumed_cost_usd is None or not _money_close(
        plan.starting_fuel_consumed_cost_usd, Fraction(price0) * starting_used
    ):
        errors.append("reported starting-fuel cost is wrong")
    return errors
