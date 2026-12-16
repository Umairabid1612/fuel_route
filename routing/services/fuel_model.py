"""Fuel-planning domain types (pure Python; no Django, HTTP or database access).

Units: distance in miles, fuel in US gallons, money in USD. Distances and fuel quantities are
exact rationals (``fractions.Fraction``), so conservation and capacity checks are exact and fuel
is never rounded internally. Prices are ``Decimal``; money is computed exactly and converted to
``Decimal`` with ``MONEY_PRECISION`` significant digits. Round to cents for display only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext
from fractions import Fraction

from routing.services.errors import InvalidParameter

TANK_CAPACITY_GAL = Fraction(50)
MILES_PER_GALLON = Fraction(10)
FULL_TANK_RANGE_MI = TANK_CAPACITY_GAL * MILES_PER_GALLON
DEFAULT_INITIAL_FUEL_GAL = TANK_CAPACITY_GAL
METERS_PER_MILE = Fraction("1609.344")
MONEY_PRECISION = 34
CENT = Decimal("0.01")

MODEL_FIXED_ROUTE = "fixed_route_zero_detour"
MODEL_ESTIMATED_DETOUR = "estimated_detour"
MODEL_BASELINE = "baseline_furthest_reachable_fill"


def exact_number(
    value: object,
    field: str,
    *,
    minimum: Fraction | None = None,
    maximum: Fraction | None = None,
) -> Fraction:
    """Convert int/float/Decimal/Fraction to an exact Fraction, rejecting bool and non-finite."""
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal | Fraction):
        raise InvalidParameter(f"{field} must be a number.", details={"field": field})
    if isinstance(value, Decimal) and not value.is_finite():
        raise InvalidParameter(f"{field} must be finite.", details={"field": field})
    if isinstance(value, float) and not math.isfinite(value):
        raise InvalidParameter(f"{field} must be finite.", details={"field": field})
    out = Fraction(value)
    if minimum is not None and out < minimum:
        raise InvalidParameter(f"{field} must be at least {minimum}.", details={"field": field})
    if maximum is not None and out > maximum:
        raise InvalidParameter(f"{field} must be at most {maximum}.", details={"field": field})
    return out


def positive_price(value: object, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | Decimal):
        raise InvalidParameter(f"{field} must be a Decimal price.", details={"field": field})
    price = Decimal(value)
    if not price.is_finite() or price <= 0:
        raise InvalidParameter(
            f"{field} must be a positive finite price.", details={"field": field}
        )
    return price


def meters_to_miles(meters: float) -> Fraction:
    return exact_number(meters, "distance_m", minimum=Fraction(0)) / METERS_PER_MILE


def to_decimal(value: Fraction) -> Decimal:
    """Exact rational → Decimal with MONEY_PRECISION significant digits (half-even)."""
    with localcontext() as ctx:
        ctx.prec = MONEY_PRECISION
        return Decimal(value.numerator) / Decimal(value.denominator)


def round_cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class StationOption:
    """One way to buy fuel: a station at one route encounter.

    ``position_mi`` is the chainage of the station's projection on the route.
    ``detour_one_way_mi`` is the estimated distance from the route to the station (driven twice
    when visiting). ``location_id`` groups colocated stations (same physical stop); with
    ``encounter`` it identifies one physical visit opportunity.
    """

    station_id: str
    position_mi: Fraction
    price_per_gal: Decimal
    detour_one_way_mi: Fraction = Fraction(0)
    location_id: str = ""
    encounter: int = 0
    colocated_rank: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.station_id, str) or not self.station_id:
            raise InvalidParameter("station_id must be a non-empty string.")
        set_ = object.__setattr__
        set_(
            self,
            "position_mi",
            exact_number(self.position_mi, "position_mi", minimum=Fraction(0)),
        )
        set_(self, "price_per_gal", positive_price(self.price_per_gal, "price_per_gal"))
        set_(
            self,
            "detour_one_way_mi",
            exact_number(self.detour_one_way_mi, "detour_one_way_mi", minimum=Fraction(0)),
        )
        set_(self, "location_id", self.location_id or self.station_id)
        if isinstance(self.encounter, bool) or not isinstance(self.encounter, int):
            raise InvalidParameter("encounter must be an integer.")
        if isinstance(self.colocated_rank, bool) or not isinstance(self.colocated_rank, int):
            raise InvalidParameter("colocated_rank must be an integer.")

    @property
    def option_id(self) -> tuple[str, int]:
        return (self.station_id, self.encounter)

    @property
    def visit_key(self) -> tuple[str, int]:
        return (self.location_id, self.encounter)


@dataclass(frozen=True)
class FuelProblem:
    route_distance_mi: Fraction
    stations: tuple[StationOption, ...] = ()
    initial_fuel_gal: Fraction = DEFAULT_INITIAL_FUEL_GAL
    reserve_gal: Fraction = Fraction(0)
    initial_fuel_price_per_gal: Decimal | None = None

    def __post_init__(self) -> None:
        set_ = object.__setattr__
        distance = exact_number(self.route_distance_mi, "route_distance_mi", minimum=Fraction(0))
        set_(self, "route_distance_mi", distance)
        initial = self.initial_fuel_gal
        set_(
            self,
            "initial_fuel_gal",
            exact_number(
                DEFAULT_INITIAL_FUEL_GAL if initial is None else initial,
                "initial_fuel_gallons",
                minimum=Fraction(0),
                maximum=TANK_CAPACITY_GAL,
            ),
        )
        set_(
            self,
            "reserve_gal",
            exact_number(
                self.reserve_gal, "reserve_gallons", minimum=Fraction(0), maximum=TANK_CAPACITY_GAL
            ),
        )
        if self.initial_fuel_price_per_gal is not None:
            set_(
                self,
                "initial_fuel_price_per_gal",
                positive_price(self.initial_fuel_price_per_gal, "initial_fuel_price_per_gallon"),
            )
        stations = tuple(self.stations)
        seen: set[tuple[str, int]] = set()
        for st in stations:
            if not isinstance(st, StationOption):
                raise InvalidParameter("stations must be StationOption objects.")
            if st.position_mi > distance:
                raise InvalidParameter(
                    "A station lies beyond the end of the route.",
                    details={"station_id": st.station_id},
                )
            if st.option_id in seen:
                raise InvalidParameter(
                    "Duplicate station option (same station and encounter).",
                    details={"station_id": st.station_id, "encounter": st.encounter},
                )
            seen.add(st.option_id)
        set_(self, "stations", stations)


@dataclass(frozen=True)
class PlannedStop:
    option: StationOption
    route_miles_from_previous: Fraction
    driving_miles_from_previous: Fraction
    route_fuel_on_arrival_gal: Fraction
    fuel_on_arrival_gal: Fraction
    purchase_gal: Fraction
    fuel_on_departure_gal: Fraction
    route_fuel_on_rejoin_gal: Fraction
    cost_usd: Decimal


@dataclass(frozen=True)
class FuelPlan:
    model: str
    includes_detours: bool
    stops: tuple[PlannedStop, ...]
    route_distance_mi: Fraction
    detour_miles: Fraction
    starting_fuel_gal: Fraction
    fuel_consumed_gal: Fraction
    fuel_purchased_gal: Fraction
    remaining_fuel_gal: Fraction
    reserve_gal: Fraction
    purchase_cost_exact: Fraction
    purchase_cost_usd: Decimal
    starting_fuel_consumed_gal: Fraction
    starting_fuel_consumed_cost_usd: Decimal | None
    feasible: bool = True

    @property
    def driving_miles(self) -> Fraction:
        return self.route_distance_mi + self.detour_miles


@dataclass(frozen=True)
class Infeasible:
    model: str
    reason: str
    message: str
    reachable_mi: Fraction | None = None
    blocked_at_mi: Fraction | None = None
    feasible: bool = False


PlanResult = FuelPlan | Infeasible


@dataclass(frozen=True)
class TripFuelResult:
    optimized: PlanResult
    fixed_route: PlanResult
    baseline: PlanResult
    savings_usd: Decimal | None
    savings_note: str
