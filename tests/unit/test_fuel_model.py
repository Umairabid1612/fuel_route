from decimal import Decimal
from fractions import Fraction

import pytest

from routing.services.errors import InvalidParameter
from routing.services.fuel_model import (
    FULL_TANK_RANGE_MI,
    FuelProblem,
    StationOption,
    meters_to_miles,
    round_cents,
    to_decimal,
)


def station(sid="A", x=100, price="3.00", **kw):
    return StationOption(sid, x, Decimal(price), **kw)


def test_vehicle_constants():
    assert FULL_TANK_RANGE_MI == 500


def test_initial_fuel_defaults_to_full_tank():
    assert FuelProblem(100).initial_fuel_gal == 50
    assert FuelProblem(100, initial_fuel_gal=None).initial_fuel_gal == 50


@pytest.mark.parametrize("value", [0, 50, Decimal("12.5"), Fraction(77, 3), 49.75])
def test_initial_fuel_accepts_bounds_and_fractions(value):
    assert FuelProblem(100, initial_fuel_gal=value).initial_fuel_gal == Fraction(value)


@pytest.mark.parametrize(
    "value",
    [
        -1,
        Decimal("-0.01"),
        50.0001,
        Decimal("51"),
        float("nan"),
        float("inf"),
        Decimal("NaN"),
        Decimal("Infinity"),
        True,
        "50",
        [50],
    ],
)
def test_initial_fuel_rejects_invalid(value):
    with pytest.raises(InvalidParameter):
        FuelProblem(100, initial_fuel_gal=value)


@pytest.mark.parametrize("value", [-1, 51, float("nan"), "5", False])
def test_reserve_rejects_invalid(value):
    with pytest.raises(InvalidParameter):
        FuelProblem(100, reserve_gal=value)


@pytest.mark.parametrize("value", [-0.5, float("inf"), float("nan"), "100", None])
def test_route_distance_rejects_invalid(value):
    with pytest.raises(InvalidParameter):
        FuelProblem(value)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"x": -1},
        {"x": float("nan")},
        {"price": "0"},
        {"price": "-3"},
        {"price": "NaN"},
        {"detour_one_way_mi": -0.1},
        {"detour_one_way_mi": float("inf")},
        {"encounter": True},
    ],
)
def test_station_rejects_invalid(kwargs):
    with pytest.raises(InvalidParameter):
        station(**kwargs)


def test_station_rejects_float_price_and_empty_id():
    with pytest.raises(InvalidParameter):
        StationOption("A", 1, 3.2)
    with pytest.raises(InvalidParameter):
        StationOption("", 1, Decimal("3.2"))


def test_problem_rejects_station_beyond_route_and_duplicates():
    with pytest.raises(InvalidParameter):
        FuelProblem(100, (station(x=101),))
    with pytest.raises(InvalidParameter):
        FuelProblem(100, (station(x=10), station(x=20)))
    FuelProblem(100, (station(x=10), station(x=90, encounter=1)))


def test_starting_fuel_price_validation():
    assert FuelProblem(1, initial_fuel_price_per_gal=Decimal("3.5")).initial_fuel_price_per_gal
    for bad in (Decimal("0"), Decimal("-1"), 3.5):
        with pytest.raises(InvalidParameter):
            FuelProblem(1, initial_fuel_price_per_gal=bad)


def test_location_defaults_to_station_id():
    assert station().location_id == "A"
    assert station(location_id="pl_1").visit_key == ("pl_1", 0)


def test_meters_to_miles_is_exact():
    assert meters_to_miles(Decimal("1609.344")) == 1
    assert meters_to_miles(Decimal("804672")) == 500
    assert abs(meters_to_miles(1609.344) - 1) < Fraction(1, 10**12)


def test_money_conversion_and_display_rounding():
    assert to_decimal(Fraction(1784, 10)) == Decimal("178.4")
    third = to_decimal(Fraction(1, 3))
    assert len(third.as_tuple().digits) == 34
    assert round_cents(Decimal("2.345")) == Decimal("2.35")
    assert round_cents(Decimal("2.3449999")) == Decimal("2.34")
