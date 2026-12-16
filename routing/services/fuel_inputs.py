"""Build a FuelProblem from Phase 2 corridor candidates (no Django import).

Every route occurrence of a station becomes its own option, so a station passed twice (hairpin,
loop) is considered at both positions. The detour is the occurrence's lateral offset, driven
out and back: the same straight-line lower bound Phase 2 reports, not a verified road distance.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from fractions import Fraction
from typing import Protocol

from routing.services.errors import InvalidParameter
from routing.services.fuel_model import FuelProblem, StationOption, meters_to_miles

CHAINAGE_OVERSHOOT_TOLERANCE_M = 1.0


class _Occurrence(Protocol):
    chainage_m: float
    lateral_m: float


class _Candidate(Protocol):
    opis_id: str
    physical_location_key: str
    colocated_rank: int | None
    median_price: Decimal
    occurrences: tuple[_Occurrence, ...]


def station_options(
    candidates: Iterable[_Candidate], route_distance_m: float
) -> tuple[StationOption, ...]:
    end = meters_to_miles(route_distance_m)
    out: list[StationOption] = []
    for c in candidates:
        for encounter, occ in enumerate(c.occurrences):
            chainage = float(occ.chainage_m)
            if chainage > float(route_distance_m) + CHAINAGE_OVERSHOOT_TOLERANCE_M:
                raise InvalidParameter(
                    "Candidate chainage is beyond the route end.", details={"station": c.opis_id}
                )
            out.append(
                StationOption(
                    station_id=c.opis_id,
                    position_mi=min(meters_to_miles(max(chainage, 0.0)), end),
                    price_per_gal=c.median_price,
                    detour_one_way_mi=meters_to_miles(float(occ.lateral_m)),
                    location_id=c.physical_location_key,
                    encounter=encounter,
                    colocated_rank=c.colocated_rank or 0,
                )
            )
    return tuple(out)


def problem_from_candidates(
    candidates: Iterable[_Candidate],
    route_distance_m: float,
    *,
    initial_fuel_gallons: object = None,
    reserve_gallons: object = 0,
    initial_fuel_price_per_gallon: Decimal | None = None,
) -> FuelProblem:
    """Bridge Phase 2 corridor output to the optimizer (meters → miles, optional F0/reserve)."""
    return FuelProblem(
        route_distance_mi=meters_to_miles(route_distance_m),
        stations=station_options(candidates, route_distance_m),
        initial_fuel_gal=initial_fuel_gallons,
        reserve_gal=Fraction(0) if reserve_gallons is None else reserve_gallons,
        initial_fuel_price_per_gal=initial_fuel_price_per_gallon,
    )
