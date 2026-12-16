from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

import pytest

from routing.services.fuel_model import FuelProblem, StationOption
from routing.services.fuel_simulation import validate_plan
from routing.services.optimizer import fixed_route_plan

PROBLEM = FuelProblem(
    1100, (StationOption("B", 480, Decimal("3.20")), StationOption("C", 760, Decimal("2.80")))
)
PLAN = fixed_route_plan(PROBLEM)


def with_stop(index, **changes):
    stops = list(PLAN.stops)
    stops[index] = replace(stops[index], **changes)
    return replace(PLAN, stops=tuple(stops))


def test_valid_plan_has_no_violations():
    assert validate_plan(PROBLEM, PLAN) == []


@pytest.mark.parametrize(
    "plan, expected",
    [
        (with_stop(1, purchase_gal=Fraction(60)), "tank capacity exceeded"),
        (with_stop(0, purchase_gal=Fraction(-1)), "purchase must be positive"),
        (with_stop(0, purchase_gal=Fraction(10)), "runs out of fuel"),
        (with_stop(0, cost_usd=Decimal("83.21")), "reported cost is wrong"),
        (with_stop(1, fuel_on_arrival_gal=Fraction(1)), "station arrival fuel is wrong"),
        (replace(PLAN, remaining_fuel_gal=Fraction(1)), "remaining fuel is wrong"),
        (replace(PLAN, fuel_purchased_gal=Fraction(59)), "purchased fuel is wrong"),
        (replace(PLAN, purchase_cost_usd=Decimal("178.41")), "total purchase cost is wrong"),
        (replace(PLAN, stops=PLAN.stops[::-1]), "not in route order"),
        (replace(PLAN, stops=(PLAN.stops[0], PLAN.stops[0])), "visited twice"),
        (replace(PLAN, starting_fuel_consumed_cost_usd=Decimal("1")), "without a starting-fuel"),
        (
            with_stop(0, option=StationOption("X", 480, Decimal("1.00"))),
            "not part of the problem",
        ),
    ],
)
def test_tampered_plans_are_rejected(plan, expected):
    errors = validate_plan(PROBLEM, plan)
    assert any(expected in e for e in errors), errors


def test_reserve_violation_is_detected():
    stricter = replace(PROBLEM, reserve_gal=Fraction(1))
    assert "arrives below the destination reserve" in validate_plan(stricter, PLAN)


def test_conservation_violation_is_detected():
    errors = validate_plan(PROBLEM, replace(PLAN, fuel_consumed_gal=Fraction(100)))
    assert "reported consumed fuel is wrong" in errors
