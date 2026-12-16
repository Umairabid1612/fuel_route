"""Validate optimize-trip API inputs before any external HTTP call."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from django.conf import settings

from routing.services.errors import InvalidLocation, InvalidParameter
from routing.services.fuel_model import (
    TANK_CAPACITY_GAL,
    exact_number,
    positive_price,
)
from routing.services.locations import validate_coordinates
from routing.services.route_corridor import METERS_PER_MILE, validate_corridor

DEFAULT_CORRIDOR_MILES = 1.0


def _validate_endpoint(value: object, field: str) -> object:
    if isinstance(value, str):
        text = " ".join(value.split())
        if not text:
            raise InvalidLocation(f"{field} must not be empty.")
        return value
    if isinstance(value, Mapping):
        if "lat" not in value or "lon" not in value:
            raise InvalidLocation(f"{field} requires both 'lat' and 'lon'.")
        validate_coordinates(value["lat"], value["lon"])
        return value
    raise InvalidLocation(f"{field} must be an address string or a {{lat, lon}} object.")


@dataclass(frozen=True)
class OptimizeTripParams:
    start: object
    finish: object
    initial_fuel_gallons: Fraction
    reserve_gallons: Fraction
    corridor_m: float
    initial_fuel_price_per_gallon: Decimal | None


def _corridor_miles_to_meters(corridor_miles: object) -> float:
    miles = exact_number(
        DEFAULT_CORRIDOR_MILES if corridor_miles is None else corridor_miles,
        "corridor_miles",
        minimum=Fraction(0),
    )
    meters = float(miles) * METERS_PER_MILE
    return validate_corridor(meters)


def validate_optimize_payload(data: Mapping) -> OptimizeTripParams:
    """Parse and bound-check optimize JSON before any Geoapify call.

    Raises ``InvalidParameter`` / ``InvalidLocation`` (mapped to HTTP 400). Tank capacity
    is fixed at 50 gal; ``initial_fuel_gallons`` defaults to 50; corridor miles convert
    to meters and are clamped to Phase 2 bounds in ``validate_corridor``.
    """
    if not isinstance(data, Mapping):
        raise InvalidParameter("Request body must be a JSON object.")
    if "start" not in data:
        raise InvalidParameter("start is required.", details={"field": "start"})
    if "finish" not in data:
        raise InvalidParameter("finish is required.", details={"field": "finish"})

    start = _validate_endpoint(data["start"], "start")
    finish = _validate_endpoint(data["finish"], "finish")

    initial = exact_number(
        data.get("initial_fuel_gallons", 50),
        "initial_fuel_gallons",
        minimum=Fraction(0),
        maximum=TANK_CAPACITY_GAL,
    )
    reserve = exact_number(
        data.get("reserve", 0),
        "reserve",
        minimum=Fraction(0),
        maximum=TANK_CAPACITY_GAL,
    )
    price_field = "initial_fuel_price_per_gallon"
    raw_price = data.get(price_field)
    price: Decimal | None = None
    if raw_price is not None:
        if isinstance(raw_price, str):
            try:
                raw_price = Decimal(raw_price)
            except Exception as exc:
                raise InvalidParameter(
                    f"{price_field} must be a decimal price.",
                    details={"field": price_field},
                ) from exc
        price = positive_price(raw_price, price_field)

    corridor_m = _corridor_miles_to_meters(data.get("corridor_miles"))

    cfg = settings.ROUTING
    if initial + reserve > TANK_CAPACITY_GAL:
        raise InvalidParameter(
            "initial_fuel_gallons plus reserve cannot exceed tank capacity.",
            details={
                "tank_capacity_gallons": str(TANK_CAPACITY_GAL),
                "max_http_attempts": cfg["MAX_HTTP_ATTEMPTS"],
            },
        )

    return OptimizeTripParams(
        start=start,
        finish=finish,
        initial_fuel_gallons=initial,
        reserve_gallons=reserve,
        corridor_m=corridor_m,
        initial_fuel_price_per_gallon=price,
    )